# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).
"""The ICMS definitions are loaded with noupdate, so an installed database
keeps the generic FCP of the states that only charge it on a list of
products. Bring them in line with the data, leaving alone every definition
the user has changed (another state, or bound to NCM, CEST or product)."""

from openupgradelib import openupgrade

# States whose generic FCP of 2% goes back to draft
GENERIC_2_TO_DRAFT = [
    "ba",
    "ce",
    "df",
    "es",
    "go",
    "ma",
    "mt",
    "ms",
    "mg",
    "pb",
    "pr",
    "pe",
    "pi",
    "rn",
    "rs",
    "ro",
    "sp",
    "to",
    "rr",
    "se",
]


def _generic(env, xmlid, state):
    definition = env.ref(f"l10n_br_fiscal.{xmlid}", raise_if_not_found=False)
    if (
        definition
        and definition.state == state
        and not (
            definition.ncm_ids
            or definition.nbm_ids
            or definition.cest_ids
            or definition.product_ids
        )
    ):
        return definition
    return env["l10n_br_fiscal.tax.definition"]


@openupgrade.migrate()
def migrate(env, version):
    for uf in GENERIC_2_TO_DRAFT:
        _generic(env, f"tax_icmsfcp_2_regulation_{uf}_{uf}", "approved").action_draft()
    _generic(env, "tax_icmsfcp_4_regulation_rj_rj", "approved").action_draft()
    _generic(env, "tax_icmsfcp_1_regulation_se_se", "draft").action_approve()
    _generic(env, "tax_icmsfcp_1_regulation_al_al", "draft").action_approve()
    # The definition of AP was loaded pointing to AL
    state_al = env.ref("base.state_br_al")
    state_ap = env.ref("base.state_br_ap")
    definition_ap = _generic(env, "tax_icmsfcp_nt_regulation_ap_ap", "draft")
    if definition_ap.state_from_id == state_al:
        definition_ap.write(
            {
                "state_from_id": state_ap.id,
                "state_to_ids": [(6, 0, state_ap.ids)],
                "state": "approved",
            }
        )
