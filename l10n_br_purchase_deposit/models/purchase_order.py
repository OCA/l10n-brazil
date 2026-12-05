# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import api, models
from odoo.tools import float_is_zero


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    @api.depends("state", "order_line.qty_to_invoice")
    def _get_invoiced(self):
        """A deposit still to deduct is not something to bill on its own: the
        deduction is capped by the goods of the bill, so a bill with nothing
        received would be empty. The order waits for the goods."""
        res = super()._get_invoiced()
        precision = self.env["decimal.precision"].precision_get(
            "Product Unit of Measure"
        )
        for order in self.filtered(
            lambda o: o.fiscal_operation_id and o.invoice_status == "to invoice"
        ):
            goods = order.order_line.filtered(
                lambda ln: not ln.display_type and not ln.is_deposit
            )
            if all(
                float_is_zero(ln.qty_to_invoice, precision_digits=precision)
                for ln in goods
            ):
                order.invoice_status = "no"
        return res
