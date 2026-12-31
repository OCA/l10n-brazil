# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def action_post(self):
        # purchase_deposit copies the price and the taxes of every bill line of
        # a deposit back to the order line. A deduction line holds only the
        # amount deducted by that bill: keep the deposit of the order as it is.
        deductions = self.invoice_line_ids.filtered(
            lambda ln: ln.purchase_line_id.is_deposit and ln.quantity < 0
        )
        saved = {
            po_line: (po_line.price_unit, po_line.taxes_id)
            for po_line in deductions.purchase_line_id
        }
        res = super().action_post()
        for po_line, (price_unit, taxes) in saved.items():
            if po_line.price_unit != price_unit or po_line.taxes_id != taxes:
                po_line.write(
                    {"price_unit": price_unit, "taxes_id": [(6, 0, taxes.ids)]}
                )
        return res
