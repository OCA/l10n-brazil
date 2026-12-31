# Copyright 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _is_financial_only_line(self):
        """The line deducting a down payment is not part of the fiscal document
        (the invoice carries the full value of the goods), but it must lower
        the amount to pay and the accounting entry."""
        res = super()._is_financial_only_line()
        if res or self.display_type != "product" or self.fiscal_document_line_id:
            return res
        return any(self.sale_line_ids.mapped("is_downpayment"))
