# Copyright 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestL10nBrSaleDownpayment(TransactionCase):
    """A down payment of a Brazilian order is invoiced without fiscal document
    and deducted from the final invoices, which keep the full value of the
    goods in the fiscal document."""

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
        cls.advance_account = cls.env["account.account"].create(
            {
                "code": "2.1.9.9.98",
                "name": "Customer advances",
                "account_type": "liability_current",
                "company_ids": [Command.set(cls.company.ids)],
            }
        )
        cls.product = cls.env.ref("l10n_br_fiscal.customized_development_sale")
        cls.product.invoice_policy = "delivery"
        cls.product.categ_id.with_company(
            cls.company
        ).property_account_downpayment_categ_id = cls.advance_account
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.fiscal_operation = cls.env.ref("l10n_br_fiscal.fo_venda")
        cls.fiscal_operation_line = cls.env.ref("l10n_br_fiscal.fo_venda_servico")

    def _create_order(self, qty=10.0, price=1000.0):
        order = (
            self.env["sale.order"]
            .with_company(self.company)
            .create(
                {
                    "partner_id": self.partner.id,
                    "company_id": self.company.id,
                    "fiscal_operation_id": self.fiscal_operation.id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "product_uom_qty": qty,
                                "product_uom": self.env.ref("uom.product_uom_hour").id,
                                "price_unit": price,
                                "fiscal_operation_id": self.fiscal_operation.id,
                                "fiscal_operation_line_id": (
                                    self.fiscal_operation_line.id
                                ),
                            }
                        )
                    ],
                }
            )
        )
        order.action_confirm()
        return order

    def _wizard(self, order, **values):
        ctx = {
            "active_id": order.id,
            "active_ids": order.ids,
            "active_model": "sale.order",
        }
        wizard_form = Form(self.env["sale.advance.payment.inv"].with_context(**ctx))
        for field, value in values.items():
            setattr(wizard_form, field, value)
        return wizard_form.save()

    def _down_payment(self, order, method="fixed", amount=3000.0):
        before = order.invoice_ids
        if method == "fixed":
            wizard = self._wizard(
                order, advance_payment_method="fixed", fixed_amount=amount
            )
        else:
            wizard = self._wizard(
                order, advance_payment_method="percentage", amount=amount
            )
        wizard.create_invoices()
        return order.invoice_ids - before

    def _final_invoice(self, order):
        before = order.invoice_ids
        self._wizard(order, advance_payment_method="delivered").create_invoices()
        invoice = order.invoice_ids - before
        self.assertEqual(len(invoice), 1)
        return invoice

    def _deliver(self, order, qty):
        order.order_line.filtered(
            lambda ln: not ln.is_downpayment and not ln.display_type
        ).qty_delivered = qty

    def _advance_balance(self, moves):
        return sum(
            moves.line_ids.filtered(
                lambda ln: ln.account_id == self.advance_account
            ).mapped("balance")
        )

    def _receivable(self, move):
        return sum(
            move.line_ids.filtered(lambda ln: ln.display_type == "payment_term").mapped(
                "balance"
            )
        )

    def _deduction(self, move):
        return move.invoice_line_ids.filtered(
            lambda ln: ln.display_type == "product" and ln.is_downpayment
        )

    def test_down_payment_without_fiscal_document(self):
        order = self._create_order()
        dp_invoice = self._down_payment(order, amount=3000.0)
        dp_line = order.order_line.filtered("is_downpayment").filtered(
            lambda ln: not ln.display_type
        )
        self.assertTrue(dp_line)
        self.assertFalse(dp_line.fiscal_operation_id)
        self.assertFalse(dp_line.fiscal_operation_line_id)
        self.assertFalse(dp_line.tax_id)
        self.assertFalse(dp_invoice.fiscal_operation_id)
        self.assertFalse(dp_invoice.fiscal_document_id)
        self.assertFalse(dp_invoice.invoice_line_ids.tax_ids)
        self.assertAlmostEqual(dp_invoice.amount_total, 3000.0, 2)
        self.assertAlmostEqual(self._advance_balance(dp_invoice), -3000.0, 2)
        self.assertAlmostEqual(self._receivable(dp_invoice), 3000.0, 2)

    def test_percentage_down_payment(self):
        order = self._create_order()
        dp_invoice = self._down_payment(order, method="percentage", amount=30.0)
        self.assertAlmostEqual(dp_invoice.amount_total, order.amount_total * 0.3, 2)

    def test_final_invoice_deducts_down_payment(self):
        order = self._create_order()
        dp_invoice = self._down_payment(order, amount=3000.0)
        dp_invoice.action_post()
        self._deliver(order, 10.0)
        invoice = self._final_invoice(order)

        document = invoice.fiscal_document_id
        self.assertTrue(document)
        self.assertEqual(len(document.fiscal_line_ids), 1)
        goods = order.order_line.filtered(
            lambda ln: not ln.is_downpayment and not ln.display_type
        )
        self.assertAlmostEqual(
            document.fiscal_amount_total, goods.fiscal_amount_total, 2
        )
        deduction = self._deduction(invoice)
        self.assertEqual(len(deduction), 1)
        self.assertFalse(deduction.fiscal_document_line_id)
        self.assertAlmostEqual(deduction.balance, 3000.0, 2)
        financial = invoice.amount_financial_total
        self.assertAlmostEqual(self._receivable(invoice), financial - 3000.0, 2)

        invoice.action_post()
        self.assertEqual(invoice.move_type, "out_invoice")
        self.assertAlmostEqual(invoice.amount_residual, financial - 3000.0, 2)
        self.assertAlmostEqual(self._advance_balance(dp_invoice | invoice), 0.0, 2)

    def test_partial_delivery_caps_the_deduction(self):
        order = self._create_order()
        dp_invoice = self._down_payment(order, amount=order.amount_total)
        dp_invoice.action_post()

        self._deliver(order, 6.0)
        first = self._final_invoice(order)
        first_financial = first.amount_financial_total
        self.assertEqual(first.move_type, "out_invoice")
        self.assertAlmostEqual(self._deduction(first).balance, first_financial, 2)
        self.assertAlmostEqual(self._receivable(first), 0.0, 2)
        first.action_post()
        self.assertAlmostEqual(first.amount_residual, 0.0, 2)
        self.assertAlmostEqual(self._receivable(first), 0.0, 2)
        # the deduction does not move the taxes of the goods: they stay credits
        tax_lines = first.line_ids.filtered("tax_line_id")
        self.assertTrue(tax_lines)
        self.assertTrue(all(ln.balance < 0 for ln in tax_lines))

        self._deliver(order, 10.0)
        second = self._final_invoice(order)
        left = dp_invoice.amount_total - first_financial
        self.assertAlmostEqual(self._deduction(second).balance, left, 2)
        second_financial = second.amount_financial_total
        second.action_post()
        self.assertAlmostEqual(second.amount_residual, second_financial - left, 2)
        self.assertAlmostEqual(
            self._advance_balance(dp_invoice | first | second), 0.0, 2
        )

    def _goods_order(self, lines):
        """An order with one line per (product, operation line, qty, price)."""
        order = (
            self.env["sale.order"]
            .with_company(self.company)
            .create(
                {
                    "partner_id": self.partner.id,
                    "company_id": self.company.id,
                    "fiscal_operation_id": self.fiscal_operation.id,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": product.id,
                                "product_uom_qty": qty,
                                "price_unit": price,
                                "fiscal_operation_id": line.fiscal_operation_id.id,
                                "fiscal_operation_line_id": line.id,
                            }
                        )
                        for product, line, qty, price in lines
                    ],
                }
            )
        )
        order.action_confirm()
        return order

    def test_down_payment_on_two_fiscal_documents(self):
        """Goods (NF-e) and service (NFS-e) are invoiced apart: the down payment
        is deducted once, across the two invoices."""
        goods = self.env.ref("product.product_product_12")
        goods.invoice_policy = "order"
        goods.categ_id.with_company(
            self.company
        ).property_account_downpayment_categ_id = self.advance_account
        order = self._goods_order(
            [
                (goods, self.env.ref("l10n_br_fiscal.fo_venda_venda"), 1.0, 2000.0),
                (self.product, self.fiscal_operation_line, 1.0, 1000.0),
            ]
        )
        dp_invoice = self._down_payment(order, amount=2500.0)
        dp_invoice.action_post()
        self._deliver(order, 1.0)
        before = order.invoice_ids
        self._wizard(order, advance_payment_method="delivered").create_invoices()
        finals = order.invoice_ids - before
        self.assertEqual(len(finals), 2)
        self.assertEqual(len(finals.fiscal_document_id), 2)
        for invoice in finals:
            self.assertEqual(len(invoice.fiscal_document_id.fiscal_line_ids), 1)
            self.assertFalse(self._deduction(invoice).fiscal_document_line_id)
        deducted = sum(self._deduction(finals).mapped("balance"))
        self.assertAlmostEqual(deducted, 2500.0, 2)
        finals.action_post()
        for invoice in finals:
            self.assertEqual(invoice.move_type, "out_invoice")
            self.assertGreaterEqual(invoice.amount_residual, 0.0)
        self.assertAlmostEqual(
            sum(finals.mapped("amount_residual")),
            sum(finals.mapped("amount_financial_total")) - 2500.0,
            2,
        )
        self.assertAlmostEqual(self._advance_balance(dp_invoice | finals), 0.0, 2)

    def test_bonus_line_does_not_count_for_the_deduction(self):
        """A bonus line (5.910) has no payable: the deduction stops at what the
        invoice charges and the rest of the down payment is left."""
        goods = self.env.ref("product.product_product_12")
        goods.invoice_policy = "order"
        goods.categ_id.with_company(
            self.company
        ).property_account_downpayment_categ_id = self.advance_account
        order = self._goods_order(
            [
                (goods, self.env.ref("l10n_br_fiscal.fo_venda_venda"), 1.0, 1000.0),
                (
                    goods,
                    self.env.ref("l10n_br_fiscal.fo_bonificacao_bonificacao"),
                    1.0,
                    500.0,
                ),
            ]
        )
        dp_invoice = self._down_payment(order, amount=5000.0)
        dp_invoice.action_post()
        invoice = self._final_invoice(order)
        financial = invoice.amount_financial_total
        self.assertLess(financial, 5000.0)
        self.assertEqual(len(invoice.fiscal_document_id.fiscal_line_ids), 2)
        self.assertAlmostEqual(self._deduction(invoice).balance, financial, 2)
        invoice.action_post()
        self.assertEqual(invoice.move_type, "out_invoice")
        self.assertAlmostEqual(invoice.amount_residual, 0.0, 2)
        dp_line = order.order_line.filtered("is_downpayment").filtered(
            lambda ln: not ln.display_type
        )
        self.assertAlmostEqual(
            dp_line._get_downpayment_remaining_amount(), 5000.0 - financial, 2
        )

    def test_nothing_delivered_is_not_invoiced(self):
        """A down payment alone does not make an invoice: with nothing
        delivered, there is nothing to invoice and it stays to deduct."""
        order = self._create_order()
        dp_invoice = self._down_payment(order, amount=3000.0)
        dp_invoice.action_post()
        before = order.invoice_ids
        with self.assertRaises(UserError):
            self._wizard(order, advance_payment_method="delivered").create_invoices()
        self.assertEqual(order.invoice_ids, before)

    def test_category_without_down_payment_account_is_refused(self):
        """Without the down payment account of the category, the down payment
        would be posted to the income account."""
        order = self._create_order()
        self.product.categ_id.with_company(
            self.company
        ).property_account_downpayment_categ_id = False
        with self.assertRaises(UserError):
            self._down_payment(order, amount=3000.0)
