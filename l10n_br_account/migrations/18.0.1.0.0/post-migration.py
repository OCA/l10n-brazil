# Copyright (C) 2026 - Akretion (<https://akretion.com.br>).
# @author Renato Lima <renato.lima@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade, openupgrade_180

# Company dependent fields of the module, stored in ir.property until 17.0
# and in a jsonb column of the model table since 18.0.
COMPANY_DEPENDENT_FIELDS = [
    ("l10n_br_fiscal.operation", "journal_id"),
    ("l10n_br_fiscal.operation", "fiscal_position_id"),
    ("l10n_br_fiscal.operation", "deductible_taxes"),
    ("l10n_br_fiscal.operation.line", "fiscal_position_id"),
]


@openupgrade.migrate()
def migrate(env, version):
    """Convert the company dependent fields of l10n_br_account.

    OpenUpgrade only converts the company dependent fields of the Odoo
    modules, so without this script the values of the fiscal operations
    stay in the ir_property table and the fields are empty in 18.0.

    It runs in the post-migration, as in OpenUpgrade, because the default
    properties (without res_id) are converted to ir.default, which needs the
    fields of the module loaded in the registry.
    """
    for model_name, field_name in COMPANY_DEPENDENT_FIELDS:
        openupgrade_180.convert_company_dependent(env, model_name, field_name)
