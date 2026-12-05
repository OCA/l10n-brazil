# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""A database that already has the new internal rate of AL, MA, PI or RN as an
ICMS definition keeps it: the new XML id points to it, so the data load does
not create a duplicate (rejected by the ICMS definition constraint)."""

from openupgradelib import openupgrade

NEW_DEFINITIONS = {
    "tax_icms_regulation_al_al_20_50_default": ("base.state_br_al", "tax_icms_20_50"),
    "tax_icms_regulation_ma_ma_23_default": ("base.state_br_ma", "tax_icms_23"),
    "tax_icms_regulation_pi_pi_22_50_default": ("base.state_br_pi", "tax_icms_22_50"),
    "tax_icms_regulation_rn_rn_20_default": ("base.state_br_rn", "tax_icms_20"),
}


@openupgrade.migrate()
def migrate(env, version):
    regulation = env.ref("l10n_br_fiscal.tax_icms_regulation", raise_if_not_found=False)
    if not regulation:
        return
    for definition_xmlid, (state_xmlid, tax_xmlid) in NEW_DEFINITIONS.items():
        tax = env.ref(f"l10n_br_fiscal.{tax_xmlid}", raise_if_not_found=False)
        if not tax or env.ref(
            f"l10n_br_fiscal.{definition_xmlid}", raise_if_not_found=False
        ):
            continue
        state = env.ref(state_xmlid)
        existing = env["l10n_br_fiscal.tax.definition"].search(
            [
                ("icms_regulation_id", "=", regulation.id),
                ("state_from_id", "=", state.id),
                ("state_to_ids", "in", state.ids),
                ("tax_id", "=", tax.id),
            ],
            limit=1,
        )
        if existing:
            openupgrade.add_xmlid(
                env.cr,
                "l10n_br_fiscal",
                definition_xmlid,
                "l10n_br_fiscal.tax.definition",
                existing.id,
                noupdate=True,
            )
