# Copyright 2026 KMEE INFORMATICA LTDA - Luis Felipe Mileo <mileo@kmee.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPurchaseOrderFiscalOperationForm(TransactionCase):
    """A purchase order saved without fiscal operation (the company has no
    default) gets one later in the form view: before saving, every line gets
    the operation, its taxes and its amounts; discarding the form keeps the
    order as it was."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.company.purchase_fiscal_operation_id = False
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.product = cls.env.ref("product.product_product_6")
        cls.fiscal_operation = cls.env.ref("l10n_br_fiscal.fo_compras")

    def _line_vals(self, price_unit):
        return {
            "product_id": self.product.id,
            "product_qty": 2.0,
            "price_unit": price_unit,
        }

    def _create_order_without_operation(self):
        order_form = Form(self.env["purchase.order"])
        order_form.partner_id = self.partner
        self.assertFalse(order_form.fiscal_operation_id)
        for price_unit in (100.0, 50.0):
            with order_form.order_line.new() as line_form:
                line_form.product_id = self.product
                line_form.product_qty = 2.0
                line_form.price_unit = price_unit
        order = order_form.save()
        self.assertFalse(order.fiscal_operation_id)
        self.assertFalse(order.order_line.fiscal_operation_id)
        return order

    def _reference_order(self):
        return self.env["purchase.order"].create(
            {
                "partner_id": self.partner.id,
                "fiscal_operation_id": self.fiscal_operation.id,
                "order_line": [
                    (0, 0, self._line_vals(price_unit)) for price_unit in (100.0, 50.0)
                ],
            }
        )

    def test_operation_chosen_later_recomputes_the_order(self):
        order = self._create_order_without_operation()
        reference = self._reference_order()
        self.assertTrue(reference.amount_tax)

        order_form = Form(order)
        order_form.fiscal_operation_id = self.fiscal_operation
        self.assertAlmostEqual(
            order_form.amount_financial_total,
            reference.amount_financial_total,
            places=2,
        )
        order_form.save()

        for line, ref_line in zip(order.order_line, reference.order_line, strict=True):
            self.assertEqual(line.fiscal_operation_id, self.fiscal_operation)
            self.assertEqual(
                line.fiscal_operation_line_id, ref_line.fiscal_operation_line_id
            )
            self.assertEqual(line.fiscal_tax_ids, ref_line.fiscal_tax_ids)
            self.assertEqual(line.taxes_id, ref_line.taxes_id)
            self.assertAlmostEqual(line.price_tax, ref_line.price_tax, places=2)
        self.assertAlmostEqual(order.amount_tax, reference.amount_tax, places=2)
        self.assertAlmostEqual(order.amount_total, reference.amount_total, places=2)

    def test_operation_chosen_and_discarded(self):
        order = self._create_order_without_operation()
        amount_total = order.amount_total
        order_form = Form(order)
        order_form.fiscal_operation_id = self.fiscal_operation
        self.assertAlmostEqual(
            order_form.amount_financial_total,
            self._reference_order().amount_financial_total,
            places=2,
        )
        del order_form
        order.invalidate_recordset()
        order.order_line.invalidate_recordset()
        self.assertFalse(order.fiscal_operation_id)
        self.assertFalse(order.order_line.fiscal_operation_id)
        self.assertFalse(order.order_line.fiscal_tax_ids)
        self.assertAlmostEqual(order.amount_total, amount_total, places=2)
