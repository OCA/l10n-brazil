# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestL10nBrPurchaseFutureDelivery(TransactionCase):
    """A purchase for future delivery is billed in advance by the deposit
    wizard with the simple billing of the vendor (CFOP 1.922), which carries
    the amount to pay, and the goods are billed by the deliveries (CFOP
    1.117), without amount to pay. Only the deliveries count as billed."""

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
        cls.product.product_tmpl_id.purchase_method = "receive"
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        # The 18.0 data has no purchase operations for future delivery yet
        # (they come with the catalog of fiscal operations).
        cls.future_delivery = cls._create_operation(
            "CRF", "Compra - Recebimento Futuro", "purchase", "cfop_1117", "cfop_2117"
        )
        cls.simple_billing = cls._create_operation(
            "SFC", "Simples Faturamento de Compra", "other", "cfop_1922", "cfop_2922"
        )

    @classmethod
    def _create_operation(cls, code, name, fiscal_type, internal, external):
        return cls.env["l10n_br_fiscal.operation"].create(
            {
                "code": code,
                "name": name,
                "fiscal_operation_type": "in",
                "fiscal_type": fiscal_type,
                "default_price_unit": "cost_price",
                "state": "approved",
                "line_ids": [
                    Command.create(
                        {
                            "name": name,
                            "cfop_internal_id": cls.env.ref(
                                f"l10n_br_fiscal.{internal}"
                            ).id,
                            "cfop_external_id": cls.env.ref(
                                f"l10n_br_fiscal.{external}"
                            ).id,
                            "state": "approved",
                        }
                    )
                ],
            }
        )

    def _create_order(self, qty=10.0, price=100.0):
        order = (
            self.env["purchase.order"]
            .with_company(self.company)
            .create(
                {
                    "partner_id": self.partner.id,
                    "company_id": self.company.id,
                    "fiscal_operation_id": self.future_delivery.id,
                    "order_line": [
                        Command.create(
                            {
                                "name": self.product.name,
                                "product_id": self.product.id,
                                "product_qty": qty,
                                "product_uom": self.product.uom_id.id,
                                "price_unit": price,
                                "date_planned": fields.Datetime.now(),
                                "fiscal_operation_id": self.future_delivery.id,
                                "fiscal_operation_line_id": (
                                    self.future_delivery.line_ids.id
                                ),
                            }
                        )
                    ],
                }
            )
        )
        order.order_line._onchange_fiscal_tax_ids()
        order.button_confirm()
        return order

    def _wizard(self, order):
        ctx = {
            "active_id": order.id,
            "active_ids": order.ids,
            "active_model": "purchase.order",
        }
        return Form(self.env["purchase.advance.payment.inv"].with_context(**ctx))

    def _simple_billing(self, order):
        before = order.invoice_ids
        wizard_form = self._wizard(order)
        self.assertEqual(wizard_form.fiscal_operation_id, self.simple_billing)
        wizard_form.save().create_invoices()
        bill = order.invoice_ids - before
        self.assertEqual(len(bill), 1)
        return bill

    def _delivery_bill(self, order, qty_received):
        order.order_line.qty_received = qty_received
        before = order.invoice_ids
        order.action_create_invoice()
        bill = order.invoice_ids - before
        self.assertEqual(len(bill), 1)
        return bill

    def _payable(self, bill):
        return -sum(
            bill.line_ids.filtered(lambda ln: ln.display_type == "payment_term").mapped(
                "balance"
            )
        )

    def _product_line(self, bill):
        return bill.invoice_line_ids.filtered(lambda ln: ln.display_type == "product")

    def _check_future_delivery(self, ipi_on_billing):
        order = self._create_order()
        line = order.order_line
        self.assertEqual(line.cfop_id.code, "1117")

        billing = self._simple_billing(order)
        billing_line = self._product_line(billing)
        self.assertEqual(billing.fiscal_operation_id, self.simple_billing)
        self.assertEqual(billing_line.cfop_id.code, "1922")
        self.assertEqual(billing_line.quantity, 10.0)
        self.assertFalse(order.order_line.filtered("is_deposit"))
        self.assertAlmostEqual(billing_line.ipi_value, 50.0 if ipi_on_billing else 0.0)
        self.assertAlmostEqual(
            self._payable(billing), 1050.0 if ipi_on_billing else 1000.0, 2
        )
        self.assertEqual(line.qty_invoiced, 0.0)
        self.assertEqual(line.qty_to_invoice, 0.0)

        first = self._delivery_bill(order, 6.0)
        first_line = self._product_line(first)
        self.assertEqual(first_line.cfop_id.code, "1117")
        self.assertEqual(first_line.quantity, 6.0)
        self.assertAlmostEqual(first_line.ipi_value, 0.0 if ipi_on_billing else 30.0)
        self.assertAlmostEqual(self._payable(first), 0.0, 2)
        self.assertEqual(line.qty_invoiced, 6.0)

        second = self._delivery_bill(order, 10.0)
        self.assertEqual(self._product_line(second).quantity, 4.0)
        self.assertAlmostEqual(self._payable(second), 0.0, 2)
        self.assertEqual(line.qty_invoiced, 10.0)
        self.assertEqual(line.qty_to_invoice, 0.0)

        with self.assertRaises(UserError):
            self._wizard(order).save().create_invoices()

    def test_future_delivery_ipi_on_billing(self):
        self._check_future_delivery(ipi_on_billing=True)

    def test_future_delivery_ipi_on_delivery(self):
        self.company.future_delivery_ipi = "delivery"
        self._check_future_delivery(ipi_on_billing=False)
