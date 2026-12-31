# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, models

from .document_line_mixin import MANUAL_TAX_FIELDS


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    # account.move.line pulls l10n_br_fiscal.document.line.mixin's fields
    # through _inherits, not its methods (see the comment in l10n_br_account's
    # account_move_line.py), so the manual tax dict and its resync logic
    # need the same kind of delegation wrapper as _get_report_product_code.
    def _prepare_br_manual_tax_dict(self):
        self.ensure_one()
        line = self.fiscal_document_line_id
        return line._prepare_br_manual_tax_dict() if line else {}

    @api.onchange(*MANUAL_TAX_FIELDS)
    def _onchange_manual_tax_values(self):
        for move_line in self:
            if move_line.fiscal_document_line_id:
                move_line.fiscal_document_line_id._compute_tax_fields()

    def write(self, vals):
        manual_fields_written = set(vals) & set(MANUAL_TAX_FIELDS)
        res = super().write(vals)
        if manual_fields_written:
            self.mapped("fiscal_document_line_id")._compute_tax_fields()
        return res
