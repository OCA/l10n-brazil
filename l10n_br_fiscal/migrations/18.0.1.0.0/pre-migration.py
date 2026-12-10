# Copyright (C) 2026 - Akretion (<https://akretion.com>).
# @author Raphaël Valyi <rvalyi@akretion.com>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

"""Convert the legacy plain columns of company-dependent fields to jsonb and
reset the multi-company record rule domains of the module.

Columns
-------
In 16.0 and 17.0 these fields are already company-dependent, so the ORM keeps
their values in ``ir.property`` and does not create a column for them.
Databases coming from a serie where the same field was a plain column (12.0
and older) still carry that column, and in 18.0 the ORM converts it with
``ALTER ... USING column::jsonb``: that fails on values such as ``'01'`` or
``'07'`` (not valid JSON) and cannot convert an integer column that still
carries a foreign key, aborting the upgrade of the whole module.

The values of such a column are stale, the live ones being in ``ir.property``
(converted to the jsonb column by the post-migration of this module), so they
are all attributed to the first company.  Columns that are absent or already
jsonb are skipped: the script is idempotent and safe to run again.

Record rules
------------
``security/fiscal_security.xml`` is declared with ``noupdate="1"``, so the
domain corrections made in 18.0 never reach the databases upgraded from an
older serie.  Reset the multi-company rules to the current definition, see
``_reset_multi_company_rule_domains``.
"""

import logging

import psycopg2
from openupgradelib import openupgrade

from odoo.tools import SQL

_logger = logging.getLogger(__name__)


# (table, column, is_text)
LEGACY_COLUMNS = [
    ("product_template", "fiscal_type", True),
    ("product_template", "icms_origin", True),
    (
        "l10n_br_fiscal_operation_document_type",
        "document_serie_id",
        False,
    ),
]


def _column_type(cr, table, column):
    cr.execute(
        """
        SELECT data_type
        FROM information_schema.columns
        WHERE table_schema = 'public'
          AND table_name = %s
          AND column_name = %s
        """,
        (table, column),
    )
    row = cr.fetchone()
    return row and row[0]


def _drop_foreign_keys(cr, table, column):
    """A m2o that becomes company-dependent can no longer carry an FK."""
    cr.execute(
        """
        SELECT con.conname
        FROM pg_constraint con
        JOIN pg_class rel ON rel.oid = con.conrelid
        JOIN pg_attribute att
             ON att.attrelid = rel.oid AND att.attnum = ANY (con.conkey)
        WHERE con.contype = 'f'
          AND rel.relname = %s
          AND att.attname = %s
        """,
        (table, column),
    )
    for (conname,) in cr.fetchall():
        cr.execute(
            SQL(
                "ALTER TABLE %s DROP CONSTRAINT %s",
                SQL.identifier(table),
                SQL.identifier(conname),
            )
        )
        _logger.info("l10n_br_fiscal: dropped constraint %s", conname)


def _drop_dependent_views(cr, table, column):
    """Drop (materialized) views reading the column, they are recreated by
    their own module once the ORM re-runs with the new column type."""
    cr.execute(
        """
        SELECT DISTINCT dep.relname
        FROM pg_depend d
        JOIN pg_rewrite rw ON rw.oid = d.objid
        JOIN pg_class dep ON dep.oid = rw.ev_class
        JOIN pg_class src ON src.oid = d.refobjid
        JOIN pg_attribute att
             ON att.attrelid = src.oid AND att.attnum = d.refobjsubid
        WHERE d.classid = 'pg_rewrite'::regclass
          AND d.refclassid = 'pg_class'::regclass
          AND src.relname = %s
          AND att.attname = %s
          AND dep.relkind IN ('v', 'm')
          AND dep.relname <> src.relname
        """,
        (table, column),
    )
    for (view,) in cr.fetchall():
        cr.execute(SQL("DROP VIEW IF EXISTS %s CASCADE", SQL.identifier(view)))
        _logger.warning("l10n_br_fiscal: dropped view %s", view)


def _to_company_dependent_jsonb(cr, table, column, company_id, is_text):
    col_type = _column_type(cr, table, column)
    if col_type in (None, "jsonb"):
        # column absent (module not installed) or already converted: idempotent
        return
    _logger.info(
        "l10n_br_fiscal: converting %s.%s (%s) to company-dependent jsonb",
        table,
        column,
        col_type,
    )
    _drop_foreign_keys(cr, table, column)
    cr.execute(
        SQL(
            "ALTER TABLE %s ALTER COLUMN %s DROP DEFAULT",
            SQL.identifier(table),
            SQL.identifier(column),
        )
    )
    empty = SQL("%s::text = ''", SQL.identifier(column)) if is_text else SQL("FALSE")
    query = SQL(
        """
        ALTER TABLE %s ALTER COLUMN %s TYPE jsonb
        USING (
            CASE WHEN %s IS NULL OR %s THEN NULL
                 ELSE jsonb_build_object(%s, %s) END
        )
        """,
        SQL.identifier(table),
        SQL.identifier(column),
        SQL.identifier(column),
        empty,
        str(company_id),
        SQL.identifier(column),
    )
    try:
        with cr.savepoint():
            cr.execute(query)
    except psycopg2.errors.NotSupportedError:
        _drop_dependent_views(cr, table, column)
        cr.execute(query)


@openupgrade.migrate()
def migrate(env, version):
    _convert_legacy_columns(env)
    _reset_multi_company_rule_domains(env, version)


def _convert_legacy_columns(env):
    cr = env.cr
    if not openupgrade.table_exists(cr, "product_template"):
        return
    cr.execute("SELECT id FROM res_company ORDER BY id LIMIT 1")
    row = cr.fetchone()
    company_id = row and row[0]
    if not company_id:
        _logger.warning("l10n_br_fiscal: no company, skipping conversion")
        return
    cr.execute("SELECT count(*) FROM res_company")
    if cr.fetchone()[0] > 1:
        _logger.warning(
            "l10n_br_fiscal: several companies, the legacy column values are "
            "attributed to company %s (the post-migration overwrites them "
            "with the values of ir.property)",
            company_id,
        )
    for table, column, is_text in LEGACY_COLUMNS:
        if not openupgrade.column_exists(cr, table, column):
            continue
        _to_company_dependent_jsonb(cr, table, column, company_id, is_text)


# security/fiscal_security.xml is declared ``noupdate="1"``, so a change of a
# record rule domain never reaches the databases that already have the rule.
# The multi-company domains were fixed in 18.0 to use the companies the user is
# allowed to work in instead of ``user.company_id`` (the user's *default*
# company), but the databases upgraded from 16.0 or older kept the old domain:
#
#   ['|', ('company_id', '=', False),
#         ('company_id', 'child_of', [user.company_id.id])]
#
# On a multi-company database whose companies are siblings rather than
# parent/child (typical of a group with one company per branch), the users then
# see the invoices of every company but their fiscal documents only for their
# default company, which raises on the invoice form:
#
#   Access Denied by record rules for operation: read
#     model: l10n_br_fiscal.document
#
# Reset them to the current definition.
MULTI_COMPANY_DOMAIN = "[('company_id', 'in', company_ids + [False])]"

MULTI_COMPANY_RULES = (
    "l10n_br_fiscal.l10n_br_fiscal_tax_estimate_rule",
    "l10n_br_fiscal.l10n_br_fiscal_operation_rule",
    "l10n_br_fiscal.l10n_br_fiscal_document_serie_rule",
    "l10n_br_fiscal.l10n_br_fiscal_document_rule",
    "l10n_br_fiscal.l10n_br_fiscal_document_line_rule",
    "l10n_br_fiscal.l10n_br_fiscal_document_line_report_rule",
)


def _reset_multi_company_rule_domains(env, version):
    if not version:
        # fresh install: the XML already carries the right domain
        return
    cr = env.cr
    for xmlid in MULTI_COMPANY_RULES:
        rule = env.ref(xmlid, raise_if_not_found=False)
        if not rule:
            continue
        if (rule.domain_force or "").strip() == MULTI_COMPANY_DOMAIN:
            continue
        _logger.info(
            "l10n_br_fiscal: resetting the multi-company domain of %r (was %s)",
            rule.name,
            rule.domain_force,
        )
        cr.execute(
            "UPDATE ir_rule SET domain_force = %s WHERE id = %s",
            (MULTI_COMPANY_DOMAIN, rule.id),
        )
