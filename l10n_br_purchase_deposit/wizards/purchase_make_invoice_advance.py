# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_br_fiscal.constants.fiscal import CFOP_SIMPLE_BILLING


class PurchaseAdvancePaymentInv(models.TransientModel):
    _inherit = "purchase.advance.payment.inv"

    @api.model
    def _simple_billing_operation_domain(self):
        return [
            ("fiscal_operation_type", "=", "in"),
            ("state", "=", "approved"),
            "|",
            ("line_ids.cfop_internal_id.code", "in", CFOP_SIMPLE_BILLING),
            ("line_ids.cfop_external_id.code", "in", CFOP_SIMPLE_BILLING),
        ]

    def _get_purchase_orders(self):
        return self.env["purchase.order"].browse(self.env.context.get("active_ids"))

    l10n_br_fiscal_order = fields.Boolean(compute="_compute_l10n_br_fiscal_order")

    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        string="Simple Billing Operation",
        default=lambda self: self._default_fiscal_operation_id(),
        domain=lambda self: self._simple_billing_operation_domain(),
        help="Purchase for future delivery: instead of a deposit, bill the "
        "products of the order in advance with a simple billing fiscal "
        "document (CFOP 1.922 or 2.922). The products are billed later by the "
        "delivery, under the fiscal operation of the order.",
    )

    @api.depends_context("active_ids")
    def _compute_l10n_br_fiscal_order(self):
        orders = self._get_purchase_orders()
        for wizard in self:
            wizard.l10n_br_fiscal_order = any(orders.mapped("fiscal_operation_id"))

    @api.model
    def _default_fiscal_operation_id(self):
        """An order for future delivery suggests its simple billing."""
        orders = self._get_purchase_orders()
        if any(
            line.cfop_id and line.cfop_id._is_future_delivery()
            for line in orders.order_line
        ):
            return self.env["l10n_br_fiscal.operation"].search(
                self._simple_billing_operation_domain(), order="id", limit=1
            )
        return self.env["l10n_br_fiscal.operation"]

    def create_invoices(self):
        if not self.fiscal_operation_id:
            return super().create_invoices()
        orders = self._get_purchase_orders()
        for order in orders:
            order._create_simple_billing(self.fiscal_operation_id)
        if self.env.context.get("open_bills"):
            return orders.action_view_invoice()
        return {"type": "ir.actions.act_window_close"}

    def _prepare_advance_purchase_line(self, order, product, tax_ids, amount):
        vals = super()._prepare_advance_purchase_line(order, product, tax_ids, amount)
        if order.fiscal_operation_id:
            # Taxes are on the fiscal document of the goods, not on the deposit
            vals["taxes_id"] = [(5, 0, 0)]
        return vals

    def _prepare_deposit_val(self, order, po_line, amount):
        product = self.purchase_deposit_product_id.with_company(order.company_id)
        if order.fiscal_operation_id and not product.property_account_expense_id:
            raise UserError(
                self.env._(
                    "Set the vendor deposits account (an asset account) as the "
                    "expense account of the deposit product %(product)s: "
                    "without it, the deposit would be posted to the expense "
                    "account of the product category.",
                    product=product.display_name,
                )
            )
        vals = super()._prepare_deposit_val(order, po_line, amount)
        if order.fiscal_operation_id:
            for command in vals.get("invoice_line_ids", []):
                command[2]["tax_ids"] = [(5, 0, 0)]
        return vals
