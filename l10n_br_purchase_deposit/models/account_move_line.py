# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    def _is_financial_only_line(self):
        """The line deducting a vendor deposit is not part of the fiscal
        document (the bill carries the full value of the goods), but it must
        lower the amount to pay and the accounting entry."""
        res = super()._is_financial_only_line()
        if res or self.display_type != "product" or self.fiscal_document_line_id:
            return res
        return bool(self.purchase_line_id.is_deposit)
