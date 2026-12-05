# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The ICMS definitions are loaded with noupdate, so an installed database gets
the new internal rate of AL, MA, PI and RN but keeps the old one open: close
the old one, unless it was changed on the database."""

from openupgradelib import openupgrade

CLOSED_DEFINITIONS = {
    "tax_icms_regulation_al_al_19_default": ("tax_icms_19", "2026-04-01 02:59:59"),
    "tax_icms_regulation_ma_ma_22_default": ("tax_icms_22", "2025-02-23 02:59:59"),
    "tax_icms_regulation_pi_pi_21_default": ("tax_icms_21", "2025-04-01 02:59:59"),
    "tax_icms_regulation_rn_rn_18_default": ("tax_icms_18", "2025-03-20 02:59:59"),
}


@openupgrade.migrate()
def migrate(env, version):
    for definition_xmlid, (tax_xmlid, date_end) in CLOSED_DEFINITIONS.items():
        definition = env.ref(
            f"l10n_br_fiscal.{definition_xmlid}", raise_if_not_found=False
        )
        tax = env.ref(f"l10n_br_fiscal.{tax_xmlid}", raise_if_not_found=False)
        if (
            definition
            and definition.state == "approved"
            and definition.tax_id == tax
            and not definition.date_end
        ):
            definition.date_end = date_end
