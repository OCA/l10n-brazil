# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import api, fields, models


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    @api.model_create_multi
    def create(self, vals_list):
        # The deposit is not a purchase of goods or services: it never carries
        # a fiscal operation, whatever the default of the company or the order.
        for vals in vals_list:
            if vals.get("is_deposit"):
                vals["fiscal_operation_id"] = False
                vals["fiscal_operation_line_id"] = False
        return super().create(vals_list)

    def _is_br_deposit(self):
        self.ensure_one()
        return self.is_deposit and bool(self.order_id.fiscal_operation_id)

    def _get_deposit_remaining_amount(self):
        """Amount of the deposit billed by the vendor and not deducted yet from
        the final bills, in the currency of the order."""
        self.ensure_one()
        order = self.order_id
        amount = 0.0
        for inv_line in self._get_invoice_lines():
            move = inv_line.move_id
            if move.state == "cancel":
                continue
            if move.move_type == "in_invoice":
                sign = 1
            elif move.move_type == "in_refund":
                sign = -1
            else:
                continue
            amount += sign * inv_line.currency_id._convert(
                inv_line.price_subtotal,
                order.currency_id,
                order.company_id,
                move.invoice_date or move.date or fields.Date.context_today(self),
                round=False,
            )
        return order.currency_id.round(amount)

    @api.depends("invoice_lines.price_subtotal")
    def _compute_qty_invoiced(self):
        # A final bill may deduct only part of a deposit (see
        # account.move#_cap_financial_only_deductions): what is invoiced is
        # tracked by amount, and the deposit line stays to invoice (-1) while
        # some of it is left to deduct.
        res = super()._compute_qty_invoiced()
        for line in self.filtered(lambda ln: ln._is_br_deposit()):
            remaining = line._get_deposit_remaining_amount()
            billed = line.order_id.currency_id.compare_amounts(remaining, 0.0) > 0
            line.qty_invoiced = 1.0 if billed else 0.0
            if line.order_id.state in ("purchase", "done"):
                line.qty_to_invoice = line.product_qty - line.qty_invoiced
        return res

    def _prepare_account_move_line(self, move=False):
        if self.is_deposit and (
            self.fiscal_operation_id or self.fiscal_operation_line_id or self.taxes_id
        ):
            # A deposit line made before this module was installed carries the
            # default fiscal operation of the order and its taxes: the bill
            # would add them to the taxes of the goods.
            self.write(
                {
                    "fiscal_operation_id": False,
                    "fiscal_operation_line_id": False,
                    "fiscal_tax_ids": [(5, 0, 0)],
                    "taxes_id": [(5, 0, 0)],
                }
            )
        res = super()._prepare_account_move_line(move=move)
        if self._is_br_deposit() and res.get("quantity", 0.0) < 0:
            # One deduction line with the amount still to deduct, instead of a
            # fraction of the deposit quantity, which the unit of measure
            # precision would round.
            remaining = self._get_deposit_remaining_amount()
            move_currency = move and move.currency_id or self.currency_id
            res["quantity"] = -1.0
            res["price_unit"] = self.currency_id._convert(
                remaining,
                move_currency,
                self.company_id,
                move and move.date or fields.Date.today(),
                round=False,
            )
            res["tax_ids"] = [(5, 0, 0)]
        return res
