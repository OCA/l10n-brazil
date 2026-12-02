# Copyright 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import models
from odoo.exceptions import UserError


class SaleAdvancePaymentInv(models.TransientModel):
    _inherit = "sale.advance.payment.inv"

    def _prepare_down_payment_lines_values(self, order):
        """A down payment of a Brazilian order has no fiscal document and no
        taxes: the taxes are on the fiscal document of the goods. One line per
        account, for the amount asked (fixed amount or percentage of the order
        total)."""
        if order.fiscal_operation_id:
            categories = order.order_line.filtered(
                lambda ln: not ln.display_type and not ln.is_downpayment
            ).product_id.categ_id.with_company(order.company_id)
            missing = categories.filtered(
                lambda categ: not categ.property_account_downpayment_categ_id
            )
            if missing:
                raise UserError(
                    self.env._(
                        "Set the customer advances account as the down payment "
                        "account of the product categories %(categories)s: "
                        "without it, the down payment would be posted to the "
                        "income account.",
                        categories=", ".join(missing.mapped("display_name")),
                    )
                )
        lines_values, accounts = super()._prepare_down_payment_lines_values(order)
        if not order.fiscal_operation_id or not lines_values:
            return lines_values, accounts
        if self.advance_payment_method == "percentage":
            target = order.amount_total * self.amount / 100
        else:
            target = self.fixed_amount
        total = sum(vals["price_unit"] for vals in lines_values)
        merged = {}
        for vals, account in zip(lines_values, accounts, strict=True):
            key = account.id if account else False
            if key not in merged:
                merged[key] = ({**vals, "tax_id": (), "price_unit": 0.0}, account)
            weight = vals["price_unit"] / total if total else 1.0 / len(lines_values)
            merged[key][0]["price_unit"] += target * weight
        new_values, new_accounts = [], []
        for vals, account in merged.values():
            vals["price_unit"] = order.currency_id.round(vals["price_unit"])
            new_values.append(vals)
            new_accounts.append(account)
        # rounding: the lines add up to the amount asked
        delta = order.currency_id.round(target) - sum(
            vals["price_unit"] for vals in new_values
        )
        new_values[-1]["price_unit"] += delta
        return new_values, new_accounts
