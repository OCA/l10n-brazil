# Copyright 2026 KMEE INFORMATICA LTDA - Luis Felipe Mileo <mileo@kmee.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPurchaseOrderLineFiscalOperation(TransactionCase):
    """A purchase order line without fiscal operation gets the one of the
    order, not the default of the company."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.product = cls.env.ref("product.product_product_6")
        # invoice the ordered quantity, no reception needed
        cls.product.purchase_method = "purchase"
        cls.fo_compras = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.fo_entrada_remessa = cls.env.ref("l10n_br_fiscal.fo_entrada_remessa")
        # The company default is not the operation of the order
        cls.company.purchase_fiscal_operation_id = cls.fo_entrada_remessa

    def _line_vals(self, **kwargs):
        vals = {
            "product_id": self.product.id,
            "product_qty": 2.0,
            "price_unit": 100.0,
        }
        vals.update(kwargs)
        return vals

    def _create_order(self, lines=True, **kwargs):
        vals = {
            "company_id": self.company.id,
            "partner_id": self.partner.id,
            "fiscal_operation_id": self.fo_compras.id,
        }
        if lines:
            vals["order_line"] = [(0, 0, self._line_vals())]
        vals.update(kwargs)
        return self.env["purchase.order"].create(vals)

    def test_line_follows_the_order_not_the_company(self):
        order = self._create_order()
        line = order.order_line
        self.assertEqual(line.fiscal_operation_id, self.fo_compras)
        self.assertEqual(
            line.fiscal_operation_line_id.fiscal_operation_id, self.fo_compras
        )

    def test_line_added_to_existing_order(self):
        order = self._create_order(lines=False)
        line = self.env["purchase.order.line"].create(
            dict(self._line_vals(), order_id=order.id)
        )
        self.assertEqual(line.fiscal_operation_id, self.fo_compras)

    def test_operation_given_on_the_line_is_kept(self):
        order = self._create_order(lines=False)
        line = self.env["purchase.order.line"].create(
            dict(
                self._line_vals(),
                order_id=order.id,
                fiscal_operation_id=self.fo_entrada_remessa.id,
            )
        )
        self.assertEqual(line.fiscal_operation_id, self.fo_entrada_remessa)

    def test_new_order_takes_the_company_default(self):
        order = self.env["purchase.order"].create(
            {
                "company_id": self.company.id,
                "partner_id": self.partner.id,
                "order_line": [(0, 0, self._line_vals())],
            }
        )
        self.assertEqual(order.fiscal_operation_id, self.fo_entrada_remessa)
        self.assertEqual(order.order_line.fiscal_operation_id, self.fo_entrada_remessa)

    def test_order_gets_its_operation_after_the_lines(self):
        order = self._create_order(fiscal_operation_id=False)
        self.assertFalse(order.order_line.fiscal_operation_id)
        order.fiscal_operation_id = self.fo_compras
        self.assertEqual(order.order_line.fiscal_operation_id, self.fo_compras)

    def test_copy_of_order(self):
        order = self._create_order()
        order.order_line.fiscal_operation_id = False
        new_order = order.copy()
        self.assertEqual(new_order.order_line.fiscal_operation_id, self.fo_compras)

    def test_invoice_of_order_created_by_code(self):
        order = self._create_order()
        order.button_confirm()
        order.action_create_invoice()
        invoice = order.invoice_ids
        self.assertEqual(len(invoice), 1)
        self.assertEqual(invoice.fiscal_operation_id, self.fo_compras)
        inv_line = invoice.invoice_line_ids
        self.assertEqual(inv_line.fiscal_operation_id, self.fo_compras)
        self.assertTrue(inv_line.fiscal_document_line_id)

    def test_sections_and_notes(self):
        """Sections and notes are not fiscal items: no operation for them."""
        order = self._create_order(lines=False)
        note_vals = {"product_qty": 0.0}
        order.order_line = [
            (0, 0, dict(note_vals, display_type="line_section", name="Section")),
            (0, 0, self._line_vals()),
            (0, 0, dict(note_vals, display_type="line_note", name="Note")),
        ]
        product_line = order.order_line.filtered(lambda ln: not ln.display_type)
        self.assertEqual(product_line.fiscal_operation_id, self.fo_compras)
        self.assertFalse((order.order_line - product_line).fiscal_operation_id)

    def test_order_operation_removed(self):
        """An order without operation does not change its lines."""
        order = self._create_order()
        order.fiscal_operation_id = False
        self.assertEqual(order.order_line.fiscal_operation_id, self.fo_compras)
