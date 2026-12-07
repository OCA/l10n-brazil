# Copyright 2026 Falker
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestInvoiceFiscalConversion(TransactionCase):
    def _invoice_with_conversion(self, partial):
        company = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        self.env.user.company_ids |= company
        self.env.user.company_id = company
        order = self.env.ref("l10n_br_sale.lc_so_only_products")
        lines = order.order_line.filtered(lambda line: not line.display_type)
        source = lines.sorted("id")[:1]
        self.assertEqual(source.product_uom_qty, 2)
        self.assertEqual(source.price_unit, 500)
        source.write({"fiscal_quantity": 20, "fiscal_price": 50})
        self.env.flush_all()
        origin_icms = source.icms_value
        self.assertGreater(origin_icms, 0)
        ratio = 0.5 if partial else 1.0
        for line in lines:
            line.product_id.invoice_policy = "delivery" if partial else "order"
        order.action_confirm()
        if partial:
            for line in lines:
                line.qty_delivered = line.product_uom_qty * ratio
        invoice = order._create_invoices()
        self.assertEqual(len(invoice), 1)
        target = invoice.invoice_line_ids.filtered(
            lambda line: source in line.sale_line_ids
        )
        self.assertEqual(len(target), 1)
        self.env.flush_all()
        with self.subTest(field="commercial_quantity"):
            self.assertAlmostEqual(target.quantity, 2 * ratio)
        with self.subTest(field="fiscal_quantity"):
            self.assertAlmostEqual(target.fiscal_quantity, 20 * ratio)
        with self.subTest(field="fiscal_price"):
            self.assertAlmostEqual(target.fiscal_price, 50)
        with self.subTest(field="icms"):
            self.assertAlmostEqual(target.icms_value, origin_icms * ratio, 2)
        with self.subTest(field="balanced"):
            self.assertAlmostEqual(sum(invoice.line_ids.mapped("balance")), 0, 2)

    def test_full_invoice_keeps_manual_fiscal_conversion(self):
        self._invoice_with_conversion(partial=False)

    def test_partial_invoice_scales_manual_fiscal_conversion(self):
        self._invoice_with_conversion(partial=True)
