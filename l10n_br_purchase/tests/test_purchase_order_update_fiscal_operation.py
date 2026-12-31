# Copyright 2026 KMEE INFORMATICA LTDA - Luis Felipe Mileo <mileo@kmee.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPurchaseOrderUpdateFiscalOperation(TransactionCase):
    """Changing the operation of the order does not change the lines that
    have one; the Update Lines button gives it to all of them."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.product = cls.env.ref("product.product_product_6")
        cls.operation = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.new_operation = cls.env.ref("l10n_br_fiscal.fo_entrada_remessa")

    def test_update_fiscal_operation_lines(self):
        order_form = Form(self.env["purchase.order"])
        order_form.partner_id = self.partner
        order_form.fiscal_operation_id = self.operation
        for price_unit in (100.0, 50.0):
            with order_form.order_line.new() as line_form:
                line_form.product_id = self.product
                line_form.product_qty = 2.0
                line_form.price_unit = price_unit
        order = order_form.save()
        lines = order.order_line
        self.assertEqual(lines.fiscal_operation_id, self.operation)
        cfop = lines[0].cfop_id

        order_form = Form(order)
        order_form.fiscal_operation_id = self.new_operation
        self.assertTrue(order_form.show_update_fiscal_operation)
        order_form.save()
        self.assertEqual(lines.fiscal_operation_id, self.operation)

        order.action_update_fiscal_operation_lines()
        for line in lines:
            self.assertEqual(line.fiscal_operation_id, self.new_operation)
            self.assertEqual(
                line.fiscal_operation_line_id.fiscal_operation_id, self.new_operation
            )
            self.assertNotEqual(line.cfop_id, cfop)
            self.assertEqual(
                line.taxes_id,
                line.fiscal_tax_ids.account_taxes(
                    user_type="purchase",
                    fiscal_operation=self.new_operation,
                    company=line.company_id,
                ),
            )
