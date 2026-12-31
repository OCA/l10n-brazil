# Copyright 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import Command
from odoo.tests import Form, TransactionCase, tagged

from odoo.addons.stock_picking_invoicing.tests.tools import (
    create_with_form_inv_onshipping,
)


@tagged("post_install", "-at_install")
class TestL10nBrSaleStockDownpayment(TransactionCase):
    """A down payment is deducted from the invoices made from the pickings,
    which keep the full value of the goods in the fiscal document."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.env = cls.env(
            context=dict(cls.env.context, allowed_company_ids=cls.company.ids)
        )
        cls.company.sale_invoicing_policy = "stock_picking"
        cls.advance_account = cls.env["account.account"].create(
            {
                "code": "2.1.9.9.97",
                "name": "Customer advances",
                "account_type": "liability_current",
                "company_ids": [Command.set(cls.company.ids)],
            }
        )
        cls.goods = cls.env.ref("product.product_product_12")
        cls.goods.write({"is_storable": True, "invoice_policy": "delivery"})
        cls.goods.categ_id.with_company(
            cls.company
        ).property_account_downpayment_categ_id = cls.advance_account
        warehouse = cls.env["stock.warehouse"].search(
            [("company_id", "=", cls.company.id)], limit=1
        )
        cls.env["stock.quant"]._update_available_quantity(
            cls.goods, warehouse.lot_stock_id, 10.0
        )
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.operation_line = cls.env.ref("l10n_br_fiscal.fo_venda_venda")

    def _order(self):
        order = (
            self.env["sale.order"]
            .with_company(self.company)
            .create(
                {
                    "partner_id": self.partner.id,
                    "company_id": self.company.id,
                    "fiscal_operation_id": self.operation_line.fiscal_operation_id.id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": self.goods.id,
                                "product_uom_qty": 10.0,
                                "price_unit": 1000.0,
                                "fiscal_operation_id": (
                                    self.operation_line.fiscal_operation_id.id
                                ),
                                "fiscal_operation_line_id": self.operation_line.id,
                            }
                        )
                    ],
                }
            )
        )
        order.action_confirm()
        return order

    def _down_payment(self, order, amount):
        wizard = Form(
            self.env["sale.advance.payment.inv"].with_context(
                active_id=order.id,
                active_ids=order.ids,
                active_model="sale.order",
            )
        )
        wizard.advance_payment_method = "fixed"
        wizard.fixed_amount = amount
        before = order.invoice_ids
        wizard.save().create_invoices()
        return order.invoice_ids - before

    def _deliver(self, picking, qty):
        picking.action_assign()
        picking.move_ids.write({"quantity": qty, "picked": True})
        result = picking.button_validate()
        if isinstance(result, dict) and result.get("res_model"):
            Form(
                self.env[result["res_model"]].with_context(**result["context"])
            ).save().process()
        self.assertEqual(picking.state, "done")
        return picking.backorder_ids

    def _invoice(self, picking):
        self.assertEqual(picking.invoice_state, "2binvoiced")
        invoice = create_with_form_inv_onshipping(self.env, picking)
        self.assertEqual(len(invoice), 1)
        return invoice

    def _post(self, invoice):
        # With every module installed, the demo data can leave an archived
        # bank account as the recipient of the picking invoice, and the core
        # refuses to post it; the sale order invoice sets an active one.
        if invoice.partner_bank_id and not invoice.partner_bank_id.active:
            invoice.partner_bank_id = False
        invoice.action_post()

    def _deduction(self, invoice):
        return invoice.invoice_line_ids.filtered(
            lambda ln: ln.display_type == "product" and ln.is_downpayment
        )

    def _receivable(self, invoice):
        return sum(
            invoice.line_ids.filtered(
                lambda ln: ln.display_type == "payment_term"
            ).mapped("balance")
        )

    def _advance_balance(self, moves):
        return sum(
            moves.line_ids.filtered(
                lambda ln: ln.account_id == self.advance_account
            ).mapped("balance")
        )

    def test_down_payment_deducted_from_picking_invoices(self):
        order = self._order()
        dp_invoice = self._down_payment(order, 8000.0)
        self.assertFalse(dp_invoice.fiscal_document_id)
        dp_invoice.action_post()

        backorder = self._deliver(order.picking_ids, 6.0)
        self.assertTrue(backorder)
        first = self._invoice(order.picking_ids - backorder)
        self.assertEqual(len(first.fiscal_document_id.fiscal_line_ids), 1)
        # the price of the order, not the cost price of the product
        goods_line = first.invoice_line_ids.filtered("product_id")
        self.assertAlmostEqual(goods_line.price_unit, 1000.0, 2)
        deduction = self._deduction(first)
        self.assertEqual(len(deduction), 1)
        self.assertFalse(deduction.fiscal_document_line_id)
        first_financial = first.amount_financial_total
        self.assertAlmostEqual(deduction.balance, min(first_financial, 8000.0), 2)
        self._post(first)
        self.assertEqual(first.move_type, "out_invoice")
        first_deducted = deduction.balance
        self.assertAlmostEqual(
            first.amount_residual, first_financial - first_deducted, 2
        )

        self._deliver(backorder, 4.0)
        second = self._invoice(backorder)
        left = 8000.0 - first_deducted
        self.assertAlmostEqual(self._deduction(second).balance, left, 2)
        self._post(second)
        self.assertEqual(second.move_type, "out_invoice")
        self.assertAlmostEqual(
            second.amount_residual, second.amount_financial_total - left, 2
        )
        self.assertAlmostEqual(
            self._advance_balance(dp_invoice | first | second), 0.0, 2
        )
