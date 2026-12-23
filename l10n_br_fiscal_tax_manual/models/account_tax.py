# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


class AccountTax(models.Model):
    _inherit = "account.tax"

    def _add_tax_details_in_base_line(self, base_line, company, rounding_method=None):
        # l10n_br_account resolves Brazilian taxes here by calling
        # record.fiscal_tax_ids.compute_taxes(...), which is exactly the
        # method l10n_br_fiscal_tax_manual overrides to honor manual values
        # through the l10n_br_manual_tax_values context key (see models/tax.py).
        # That context only reaches record.fiscal_tax_ids if it is set on
        # `record` itself, since related field access preserves the env, so
        # the manual values are injected here, before the base_line's record
        # is used to compute the journal entry's tax amounts.
        record = base_line.get("record")
        manual_values = (
            record._prepare_br_manual_tax_dict()
            if record is not None and hasattr(record, "_prepare_br_manual_tax_dict")
            else {}
        )
        if manual_values:
            base_line["record"] = record.with_context(
                l10n_br_manual_tax_values=manual_values
            )
        return super()._add_tax_details_in_base_line(
            base_line, company, rounding_method
        )
