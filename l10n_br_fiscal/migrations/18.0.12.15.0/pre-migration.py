# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""A database that already has the new internal rate of AL, MA, PI or RN as an
ICMS definition keeps it: the new XML id points to it, so the data load does
not create a duplicate (rejected by the ICMS definition constraint).

The models of the module are not loaded yet in the pre stage: SQL only."""

from openupgradelib import openupgrade

NEW_DEFINITIONS = {
    "tax_icms_regulation_al_al_20_50_default": ("state_br_al", "tax_icms_20_50"),
    "tax_icms_regulation_ma_ma_23_default": ("state_br_ma", "tax_icms_23"),
    "tax_icms_regulation_pi_pi_22_50_default": ("state_br_pi", "tax_icms_22_50"),
    "tax_icms_regulation_rn_rn_20_default": ("state_br_rn", "tax_icms_20"),
}


def _res_id(cr, module, name):
    cr.execute(
        "SELECT res_id FROM ir_model_data WHERE module = %s AND name = %s",
        (module, name),
    )
    row = cr.fetchone()
    return row and row[0]


@openupgrade.migrate()
def migrate(env, version):
    cr = env.cr
    regulation_id = _res_id(cr, "l10n_br_fiscal", "tax_icms_regulation")
    if not regulation_id:
        return
    for definition_xmlid, (state_xmlid, tax_xmlid) in NEW_DEFINITIONS.items():
        tax_id = _res_id(cr, "l10n_br_fiscal", tax_xmlid)
        state_id = _res_id(cr, "base", state_xmlid)
        if (
            not tax_id
            or not state_id
            or _res_id(cr, "l10n_br_fiscal", definition_xmlid)
        ):
            continue
        cr.execute(
            """
            SELECT d.id
              FROM l10n_br_fiscal_tax_definition d
              JOIN l10n_br_fiscal_tax_definition_res_country_state_rel r
                ON r.l10n_br_fiscal_tax_definition_id = d.id
             WHERE d.icms_regulation_id = %s
               AND d.state_from_id = %s
               AND r.res_country_state_id = %s
               AND d.tax_id = %s
             ORDER BY d.id
             LIMIT 1
            """,
            (regulation_id, state_id, state_id, tax_id),
        )
        row = cr.fetchone()
        if row:
            openupgrade.add_xmlid(
                cr,
                "l10n_br_fiscal",
                definition_xmlid,
                "l10n_br_fiscal.tax.definition",
                row[0],
                noupdate=True,
            )
