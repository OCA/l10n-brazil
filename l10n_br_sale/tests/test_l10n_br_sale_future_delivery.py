# Copyright 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestL10nBrSaleFutureDelivery(TransactionCase):
    """A sale for future delivery is billed in advance by the down payment
    wizard with a simple billing fiscal document (CFOP 5.922), which carries
    the amount to pay, and the goods are invoiced by the deliveries (CFOP
    5.116), without amount to pay. Only the deliveries count as invoiced."""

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
        # NCM 9401.30.90, IPI 5%
        cls.product = cls.env.ref("product.product_product_12")
        cls.product.invoice_policy = "delivery"
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.future_delivery = cls.env.ref("l10n_br_fiscal.fo_entrega_futura")
        cls.simple_billing = cls.env.ref("l10n_br_fiscal.fo_simples_faturamento")

    def _create_order(self, operation=None, qty=10.0, price=100.0):
        operation = operation or self.future_delivery
        order_form = Form(
            self.env["sale.order"].with_company(self.company),
        )
        order_form.partner_id = self.partner
        order_form.fiscal_operation_id = operation
        with order_form.order_line.new() as line:
            line.product_id = self.product
            line.product_uom_qty = qty
            line.price_unit = price
        order = order_form.save()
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

    def _simple_billing(self, order):
        before = order.invoice_ids
        wizard = self._wizard(order, advance_payment_method="percentage")
        self.assertEqual(wizard.fiscal_operation_id, self.simple_billing)
        wizard.create_invoices()
        invoice = order.invoice_ids - before
        self.assertEqual(len(invoice), 1)
        return invoice

    def _delivery_invoice(self, order, qty_delivered):
        order.order_line.filtered(
            lambda ln: not ln.display_type
        ).qty_delivered = qty_delivered
        before = order.invoice_ids
        self._wizard(order, advance_payment_method="delivered").create_invoices()
        invoice = order.invoice_ids - before
        self.assertEqual(len(invoice), 1)
        return invoice

    def _receivable(self, move):
        return sum(
            move.line_ids.filtered(lambda ln: ln.display_type == "payment_term").mapped(
                "balance"
            )
        )

    def _product_line(self, move):
        return move.invoice_line_ids.filtered(lambda ln: ln.display_type == "product")

    def _check_future_delivery(self, ipi_on_billing):
        order = self._create_order()
        line = order.order_line
        self.assertEqual(line.cfop_id.code, "5116")

        billing = self._simple_billing(order)
        billing.action_post()
        billing_line = self._product_line(billing)
        self.assertEqual(billing.fiscal_operation_id, self.simple_billing)
        self.assertEqual(billing_line.cfop_id.code, "5922")
        self.assertEqual(billing_line.quantity, 10.0)
        self.assertFalse(billing.line_ids.sale_line_ids.filtered("is_downpayment"))
        self.assertAlmostEqual(billing_line.ipi_value, 50.0 if ipi_on_billing else 0.0)
        self.assertAlmostEqual(
            self._receivable(billing), 1050.0 if ipi_on_billing else 1000.0, 2
        )
        # the simple billing is not the invoice of the goods
        self.assertEqual(line.qty_invoiced, 0.0)
        self.assertEqual(line.qty_to_invoice, 0.0)
        self.assertEqual(line._get_simple_billing_qty(), 10.0)

        first = self._delivery_invoice(order, 6.0)
        first_line = self._product_line(first)
        self.assertEqual(first.fiscal_operation_id, self.future_delivery)
        self.assertEqual(first_line.cfop_id.code, "5116")
        self.assertEqual(first_line.quantity, 6.0)
        self.assertAlmostEqual(first_line.ipi_value, 0.0 if ipi_on_billing else 30.0)
        self.assertAlmostEqual(self._receivable(first), 0.0, 2)
        self.assertEqual(line.qty_invoiced, 6.0)

        second = self._delivery_invoice(order, 10.0)
        self.assertEqual(self._product_line(second).quantity, 4.0)
        self.assertAlmostEqual(self._receivable(second), 0.0, 2)
        self.assertEqual(line.qty_invoiced, 10.0)
        self.assertEqual(line.qty_to_invoice, 0.0)

        # everything is billed already
        with self.assertRaises(UserError):
            self._wizard(order, advance_payment_method="percentage").create_invoices()

    def test_future_delivery_ipi_on_billing(self):
        self.assertEqual(self.company.future_delivery_ipi, "billing")
        self._check_future_delivery(ipi_on_billing=True)

    def test_future_delivery_ipi_on_delivery(self):
        self.company.future_delivery_ipi = "delivery"
        self._check_future_delivery(ipi_on_billing=False)

    def test_regular_order_keeps_the_down_payment(self):
        """Without a future delivery the wizard suggests no operation and the
        down payment works as before."""
        order = self._create_order(operation=self.env.ref("l10n_br_fiscal.fo_venda"))
        wizard = self._wizard(order, advance_payment_method="fixed", fixed_amount=100)
        self.assertFalse(wizard.fiscal_operation_id)

    def test_cancelled_simple_billing_is_billed_again(self):
        order = self._create_order()
        billing = self._simple_billing(order)
        billing.button_cancel()
        self.assertEqual(order.order_line._get_simple_billing_qty(), 0.0)
        billing = self._simple_billing(order)
        self.assertEqual(self._product_line(billing).quantity, 10.0)
