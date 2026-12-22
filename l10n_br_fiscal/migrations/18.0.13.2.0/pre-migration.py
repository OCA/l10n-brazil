# Copyright 2026 Marcel Savegnago - Escodoo (<https://www.escodoo.com.br>).
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Convert company-dependent columns to jsonb before ``_auto_init``.

In Odoo 17, ``company_dependent=True`` fields are stored in ``ir.property``.
In Odoo 18 they are stored as jsonb maps ``{company_id: value}`` on the model
table.

``fiscal_type`` / ``icms_origin`` on ``product.template`` (and
``document_serie_id`` on ``l10n_br_fiscal.operation.document.type``) have been
``company_dependent`` since before 17.0, but long-lived databases may still
keep leftover plain columns from when those fields were regular Selections /
Many2ones. During the 18.0 module update, ``_auto_init`` then runs
``sql.convert_column(..., 'jsonb')``, which casts values with ``::jsonb``:

* selection values such as ``'09'`` raise ``InvalidTextRepresentation``;
* values such as ``'0'`` become the JSON integer ``0`` instead of a
  company-keyed object.

This pre-migration converts leftover non-jsonb columns into the expected
jsonb shape (keyed by ``company_id``, or by every company when
``company_id`` is NULL), then migrates authoritative ``ir.property`` rows via
``openupgrade_180.convert_company_dependent``.

Safe on fresh installs and already-migrated databases: missing columns and
columns that are already ``jsonb`` are skipped.
"""

import logging

from openupgradelib import openupgrade, openupgrade_180
from openupgradelib.openupgrade_tools import column_exists, table_exists

_logger = logging.getLogger(__name__)

# Leftover plain columns that Odoo 18 will try to cast to jsonb.
# cast_as forces JSON strings for selection codes like "0" / "09".
_PLAIN_COLUMNS = (
    # model, table, column, company_column, cast_as
    ("product.template", "product_template", "fiscal_type", "company_id", "text"),
    ("product.template", "product_template", "icms_origin", "company_id", "text"),
    (
        "l10n_br_fiscal.operation.document.type",
        "l10n_br_fiscal_operation_document_type",
        "document_serie_id",
        "company_id",
        "integer",
    ),
)


def _column_udt_name(cr, table, column):
    """Return the PostgreSQL udt_name for a column, or None if missing."""
    cr.execute(
        """
        SELECT udt_name
          FROM information_schema.columns
         WHERE table_schema = current_schema()
           AND table_name = %s
           AND column_name = %s
        """,
        (table, column),
    )
    row = cr.fetchone()
    return row[0] if row else None


def _convert_plain_column_to_company_dependent_jsonb(
    env, table, column, company_column, cast_as
):
    """Rewrite a leftover plain column as company-dependent jsonb.

    Idempotent: no-op when the table/column is missing or already jsonb.
    Resumes cleanly if a previous run left the temporary ``*_ou`` column.
    """
    cr = env.cr
    if not table_exists(cr, table):
        return

    old_column = f"{column}_ou"
    udt_name = _column_udt_name(cr, table, column)

    # Resume after a partial run: temporary column still present.
    if column_exists(cr, table, old_column):
        if not column_exists(cr, table, column):
            openupgrade.logged_query(
                cr,
                f'ALTER TABLE "{table}" ADD COLUMN "{column}" jsonb',
            )
        elif udt_name and udt_name != "jsonb":
            # Unexpected state: both columns exist and the target is not jsonb.
            openupgrade.logged_query(
                cr,
                f'ALTER TABLE "{table}" DROP COLUMN "{column}"',
            )
            openupgrade.logged_query(
                cr,
                f'ALTER TABLE "{table}" ADD COLUMN "{column}" jsonb',
            )
    elif not column_exists(cr, table, column):
        return
    elif udt_name == "jsonb":
        return
    else:
        _logger.info(
            "Converting %s.%s (%s) to company-dependent jsonb",
            table,
            column,
            udt_name,
        )
        openupgrade.logged_query(
            cr,
            f'ALTER TABLE "{table}" ALTER COLUMN "{column}" DROP DEFAULT',
        )
        openupgrade.logged_query(
            cr,
            f'ALTER TABLE "{table}" RENAME COLUMN "{column}" TO "{old_column}"',
        )
        openupgrade.logged_query(
            cr,
            f'ALTER TABLE "{table}" ADD COLUMN "{column}" jsonb',
        )

    if not column_exists(cr, table, old_column):
        return

    value_expr = f't."{old_column}"::{cast_as}'
    has_company = company_column and column_exists(cr, table, company_column)

    if has_company:
        openupgrade.logged_query(
            cr,
            f"""
            UPDATE "{table}" t
               SET "{column}" = jsonb_build_object(
                   t."{company_column}"::text,
                   {value_expr}
               )
             WHERE t."{old_column}" IS NOT NULL
               AND t."{company_column}" IS NOT NULL
            """,
        )
        openupgrade.logged_query(
            cr,
            f"""
            UPDATE "{table}" t
               SET "{column}" = (
                   SELECT jsonb_object_agg(c.id::text, {value_expr})
                     FROM res_company c
               )
             WHERE t."{old_column}" IS NOT NULL
               AND t."{company_column}" IS NULL
            """,
        )
    else:
        openupgrade.logged_query(
            cr,
            f"""
            UPDATE "{table}" t
               SET "{column}" = (
                   SELECT jsonb_object_agg(c.id::text, {value_expr})
                     FROM res_company c
               )
             WHERE t."{old_column}" IS NOT NULL
            """,
        )

    openupgrade.logged_query(
        cr,
        f'ALTER TABLE "{table}" DROP COLUMN "{old_column}"',
    )


@openupgrade.migrate()
def migrate(env, version):
    for _model, table, column, company_column, cast_as in _PLAIN_COLUMNS:
        _convert_plain_column_to_company_dependent_jsonb(
            env, table, column, company_column, cast_as
        )

    # Migrate ir.property rows (Odoo 17 storage) into the jsonb columns.
    # No-op when ir_property is already gone (e.g. enterprise upgrade path).
    for model, _table, column, _company_column, _cast_as in _PLAIN_COLUMNS:
        openupgrade_180.convert_company_dependent(env, model, column)
