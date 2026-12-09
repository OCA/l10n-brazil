# Copyright 2026 KMEE INFORMATICA LTDA - Luis Felipe Mileo <mileo@kmee.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSaleOrderFiscalOperationForm(TransactionCase):
    """An order saved without fiscal operation (the company has no default)
    gets one later in the form view: before saving, every line gets the
    operation, its taxes and its amounts; discarding the form keeps the order
    as it was."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.company.sale_fiscal_operation_id = False
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente1_sp")
        cls.product = cls.env.ref("product.product_product_27")
        cls.fiscal_operation = cls.env.ref("l10n_br_fiscal.fo_venda")

    def _create_order_without_operation(self):
        order_form = Form(self.env["sale.order"])
        order_form.partner_id = self.partner
        self.assertFalse(order_form.fiscal_operation_id)
        for price_unit in (100.0, 50.0):
            with order_form.order_line.new() as line_form:
                line_form.product_id = self.product
                line_form.product_uom_qty = 2.0
                line_form.price_unit = price_unit
        order = order_form.save()
        self.assertFalse(order.fiscal_operation_id)
        self.assertFalse(order.order_line.fiscal_operation_id)
        return order

    def _reference_order(self):
        """Same order created with the operation from the start."""
        return self.env["sale.order"].create(
            {
                "partner_id": self.partner.id,
                "fiscal_operation_id": self.fiscal_operation.id,
                "order_line": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "product_uom_qty": 2.0,
                            "price_unit": price_unit,
                        },
                    )
                    for price_unit in (100.0, 50.0)
                ],
            }
        )

    def test_operation_chosen_later_recomputes_the_order(self):
        order = self._create_order_without_operation()
        reference = self._reference_order()
        self.assertTrue(reference.amount_tax)

        order_form = Form(order)
        order_form.fiscal_operation_id = self.fiscal_operation
        # before saving, the form already shows the recomputed order
        self.assertAlmostEqual(order_form.amount_tax, reference.amount_tax, places=2)
        self.assertAlmostEqual(
            order_form.amount_total, reference.amount_total, places=2
        )
        for index in range(len(order.order_line)):
            with order_form.order_line.edit(index) as line_form:
                self.assertEqual(line_form.fiscal_operation_id, self.fiscal_operation)
        order_form.save()

        self.assertEqual(order.fiscal_operation_id, self.fiscal_operation)
        for line, ref_line in zip(order.order_line, reference.order_line, strict=True):
            self.assertEqual(line.fiscal_operation_id, self.fiscal_operation)
            self.assertEqual(
                line.fiscal_operation_line_id, ref_line.fiscal_operation_line_id
            )
            self.assertEqual(line.fiscal_tax_ids, ref_line.fiscal_tax_ids)
            self.assertEqual(line.tax_id, ref_line.tax_id)
            self.assertAlmostEqual(line.price_tax, ref_line.price_tax, places=2)
        self.assertAlmostEqual(order.amount_tax, reference.amount_tax, places=2)
        self.assertAlmostEqual(order.amount_total, reference.amount_total, places=2)

    def test_operation_chosen_and_discarded(self):
        order = self._create_order_without_operation()
        amount_total = order.amount_total
        order_form = Form(order)
        order_form.fiscal_operation_id = self.fiscal_operation
        self.assertNotAlmostEqual(order_form.amount_total, amount_total, places=2)
        # discard: the form is not saved
        del order_form
        order.invalidate_recordset()
        order.order_line.invalidate_recordset()
        self.assertFalse(order.fiscal_operation_id)
        self.assertFalse(order.order_line.fiscal_operation_id)
        self.assertFalse(order.order_line.fiscal_tax_ids)
        self.assertAlmostEqual(order.amount_total, amount_total, places=2)
