# Copyright 2026 Falker
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestInvoiceFiscalConversionEdges(TransactionCase):
    def _order(self):
        company = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        self.env.user.company_ids |= company
        self.env.user.company_id = company
        order = self.env.ref("l10n_br_sale.lc_so_only_products")
        source = order.order_line.filtered(lambda line: not line.display_type).sorted(
            "id"
        )[:1]
        self.env.flush_all()
        return order, source

    def test_invoice_commercial_uom_is_normalized(self):
        order, source = self._order()
        source.write({"product_uom_qty": 24, "price_unit": 500})
        self.env.flush_all()
        source.write({"fiscal_quantity": 240, "fiscal_price": 50})
        order.action_confirm()
        self.env.flush_all()
        dozen = self.env.ref("uom.product_uom_dozen")
        values = source._prepare_invoice_line()
        values.update(
            quantity=2, product_uom_id=dozen.id, uom_id=dozen.id, price_unit=6000
        )
        invoice_values = order.with_context(
            l10n_br_fiscal_active=True,
            document_type_id=source.fiscal_operation_line_id.get_document_type(
                source.company_id
            ).id,
        )._prepare_invoice()
        self.assertTrue(invoice_values.get("fiscal_operation_id"))
        invoice_values["invoice_line_ids"] = [(0, 0, values)]
        invoice = (
            self.env["account.move"]
            .with_context(l10n_br_fiscal_active=True)
            .create(invoice_values)
        )
        target = invoice.invoice_line_ids.filtered(
            lambda line: source in line.sale_line_ids
        )
        self.assertTrue(invoice.fiscal_document_id)
        self.assertTrue(target.fiscal_document_line_id)
        self.assertEqual(target.product_uom_id, dozen)
        self.assertAlmostEqual(target.quantity, 2)
        self.assertAlmostEqual(target.fiscal_quantity, 240)
        self.assertAlmostEqual(target.fiscal_price, 50)
        self.assertAlmostEqual(sum(invoice.line_ids.mapped("balance")), 0, 2)

    def test_grouped_sources_with_conflicting_conversions_are_rejected(self):
        order, source = self._order()
        other = source.copy({"order_id": order.id})
        self.env.flush_all()
        source.write({"fiscal_quantity": 20, "fiscal_price": 50})
        other.write({"fiscal_quantity": 2, "fiscal_price": 500})
        order.action_confirm()
        self.env.flush_all()
        self.assertEqual(source.product_id, other.product_id)
        self.assertEqual(source.product_uom, other.product_uom)
        values = source._prepare_invoice_line()
        values.update(quantity=4, sale_line_ids=[(6, 0, (source | other).ids)])
        invoice_values = order.with_context(
            l10n_br_fiscal_active=True,
            document_type_id=source.fiscal_operation_line_id.get_document_type(
                source.company_id
            ).id,
        )._prepare_invoice()
        self.assertTrue(invoice_values.get("fiscal_operation_id"))
        invoice_values["invoice_line_ids"] = [(0, 0, values)]
        with self.assertRaisesRegex(UserError, "different fiscal conversions"):
            with self.cr.savepoint():
                self.env["account.move"].with_context(
                    l10n_br_fiscal_active=True
                ).create(invoice_values)

    def _invoice_from_source(self, order, source, **overrides):
        values = source._prepare_invoice_line()
        values.update(overrides)
        header = order.with_context(
            l10n_br_fiscal_active=True,
            document_type_id=source.fiscal_operation_line_id.get_document_type(
                source.company_id
            ).id,
        )._prepare_invoice()
        header["invoice_line_ids"] = [(0, 0, values)]
        invoice = (
            self.env["account.move"]
            .with_context(l10n_br_fiscal_active=True)
            .create(header)
        )
        target = invoice.invoice_line_ids.filtered(
            lambda line: source in line.sale_line_ids
        )
        self.assertEqual(len(target), 1)
        self.assertTrue(target.fiscal_document_line_id)
        self.env.flush_all()
        self.assertAlmostEqual(sum(invoice.line_ids.mapped("balance")), 0, 2)
        return invoice, target

    def test_zero_source_fiscal_quantity_keeps_partial_invoice_values(self):
        order, source = self._order()
        lines = order.order_line.filtered(lambda line: not line.display_type)
        expected_base = source.icms_base / 2
        expected_icms = source.icms_value / 2
        self.assertGreater(expected_icms, 0)
        for line in lines:
            line.product_id.invoice_policy = "delivery"
        source.fiscal_quantity = 0
        self.env.flush_all()
        self.assertEqual(source.fiscal_quantity, 0)
        order.action_confirm()
        for line in lines:
            line.qty_delivered = line.product_uom_qty / 2
        invoice = order._create_invoices()
        target = invoice.invoice_line_ids.filtered(
            lambda line: source in line.sale_line_ids
        )
        self.assertEqual(len(target), 1)
        self.env.flush_all()
        self.assertEqual(source.fiscal_quantity, 0)
        self.assertAlmostEqual(target.quantity, 1)
        self.assertAlmostEqual(target.fiscal_quantity, 1)
        self.assertAlmostEqual(target.fiscal_price, 500)
        self.assertAlmostEqual(target.icms_base, expected_base, 2)
        self.assertAlmostEqual(target.icms_value, expected_icms, 2)
        self.assertGreater(target.fiscal_amount_total, 0)
        self.assertAlmostEqual(sum(invoice.line_ids.mapped("balance")), 0, 2)

    def test_different_fiscal_uom_categories_keep_prepared_invoice_values(self):
        order, source = self._order()
        unit = self.env.ref("uom.product_uom_unit")
        kg = self.env.ref("uom.product_uom_kgm")
        self.assertNotEqual(unit.category_id, kg.category_id)
        source.write({"uot_id": kg.id, "fiscal_quantity": 20, "fiscal_price": 50})
        self.env.flush_all()
        expected_base = source.icms_base / 2
        expected_icms = source.icms_value / 2
        self.assertGreater(expected_icms, 0)
        order.action_confirm()
        invoice, target = self._invoice_from_source(
            order, source, quantity=1, uot_id=unit.id, fiscal_quantity=10
        )
        self.assertEqual(source.uot_id, kg)
        self.assertEqual(target.uot_id, unit)
        self.assertAlmostEqual(target.quantity, 1)
        self.assertAlmostEqual(target.fiscal_quantity, 10)
        self.assertAlmostEqual(target.fiscal_price, 50)
        self.assertAlmostEqual(target.icms_base, expected_base, 2)
        self.assertAlmostEqual(target.icms_value, expected_icms, 2)
        self.assertGreater(invoice.amount_total, 0)

    def test_manual_source_tax_amounts_are_recomputed(self):
        order, source = self._order()
        source.write({"fiscal_quantity": 20, "fiscal_price": 50})
        self.env.flush_all()
        self.assertAlmostEqual(source.icms_base, 1032.50, 2)
        self.assertAlmostEqual(source.icms_value, 123.90, 2)
        source.write({"icms_base": 900, "icms_value": 162})
        self.env.flush_all()
        self.assertAlmostEqual(source.icms_base, 900, 2)
        self.assertAlmostEqual(source.icms_value, 162, 2)
        order.action_confirm()
        invoice, target = self._invoice_from_source(order, source)
        self.assertAlmostEqual(target.fiscal_quantity, 20)
        self.assertAlmostEqual(target.fiscal_price, 50)
        self.assertAlmostEqual(target.icms_base, 1032.50, 2)
        self.assertAlmostEqual(target.icms_value, 123.90, 2)
        self.assertAlmostEqual(source.icms_base, 900, 2)
        self.assertAlmostEqual(source.icms_value, 162, 2)
