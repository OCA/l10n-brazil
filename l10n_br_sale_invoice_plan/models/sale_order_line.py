# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models


class SaleOrderLine(models.Model):
    _inherit = "sale.order.line"

    def _deduct_downpayment_remaining_amount(self):
        # the invoice plan deducts its share of the down payment on each
        # installment (sale.invoice.plan#_compute_new_invoice_quantity)
        if self.order_id.use_invoice_plan:
            return False
        return super()._deduct_downpayment_remaining_amount()
