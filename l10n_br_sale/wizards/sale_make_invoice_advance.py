# Copyright 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_br_fiscal.constants.fiscal import CFOP_SIMPLE_BILLING


class SaleAdvancePaymentInv(models.TransientModel):
    _inherit = "sale.advance.payment.inv"

    @api.model
    def _simple_billing_operation_domain(self):
        return [
            ("fiscal_operation_type", "=", "out"),
            ("state", "=", "approved"),
            "|",
            ("line_ids.cfop_internal_id.code", "in", CFOP_SIMPLE_BILLING),
            ("line_ids.cfop_external_id.code", "in", CFOP_SIMPLE_BILLING),
        ]

    l10n_br_fiscal_order = fields.Boolean(compute="_compute_l10n_br_fiscal_order")

    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        string="Simple Billing Operation",
        compute="_compute_fiscal_operation_id",
        store=True,
        readonly=False,
        domain=lambda self: self._simple_billing_operation_domain(),
        help="Sale for future delivery: instead of a down payment, bill the "
        "products of the order in advance with a simple billing fiscal "
        "document (CFOP 5.922 or 6.922). The products are invoiced later by "
        "the delivery, under the fiscal operation of the order.",
    )

    @api.depends("sale_order_ids")
    def _compute_l10n_br_fiscal_order(self):
        for wizard in self:
            wizard.l10n_br_fiscal_order = len(wizard.sale_order_ids) == 1 and bool(
                wizard.sale_order_ids.fiscal_operation_id
            )

    @api.depends("sale_order_ids")
    def _compute_fiscal_operation_id(self):
        """An order for future delivery suggests its simple billing."""
        for wizard in self:
            operation = self.env["l10n_br_fiscal.operation"]
            order = wizard.sale_order_ids
            if len(order) == 1 and any(
                line.cfop_id and line.cfop_id._is_future_delivery()
                for line in order.order_line
            ):
                operation = operation.search(
                    self._simple_billing_operation_domain(), order="id", limit=1
                )
            wizard.fiscal_operation_id = operation

    def _l10n_br_simple_billing(self):
        self.ensure_one()
        return (
            self.advance_payment_method != "delivered"
            and self.l10n_br_fiscal_order
            and self.fiscal_operation_id
        )

    def _check_amount_is_positive(self):
        # a simple billing bills the products, not an amount
        return super(
            SaleAdvancePaymentInv,
            self.filtered(lambda wizard: not wizard._l10n_br_simple_billing()),
        )._check_amount_is_positive()

    def _create_invoices(self, sale_orders):
        self.ensure_one()
        if self._l10n_br_simple_billing():
            return sale_orders._create_simple_billing(self.fiscal_operation_id)
        return super()._create_invoices(sale_orders)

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
