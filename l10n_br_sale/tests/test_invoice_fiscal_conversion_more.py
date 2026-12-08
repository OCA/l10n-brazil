# Copyright 2026 Falker
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import logging
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from .common_fiscal_invoice import FiscalInvoiceTestMixin

LOGGER = "odoo.addons.l10n_br_account.models.account_move_line"


@tagged("post_install", "-at_install")
class TestInvoiceFiscalConversionMore(FiscalInvoiceTestMixin, TransactionCase):
    def test_second_partial_invoice_finishes_source_conversion(self):
        order, source = self._order()
        lines = order.order_line.filtered(lambda line: not line.display_type)
        source.write({"fiscal_quantity": 20, "fiscal_price": 50})
        self.env.flush_all()
        expected_icms = source.icms_value
        expected_total = source.fiscal_amount_total
        for line in lines:
            line.product_id.invoice_policy = "delivery"
        order.action_confirm()
        for line in lines:
            line.qty_delivered = line.product_uom_qty / 2
        first = order._create_invoices()
        for line in lines:
            line.qty_delivered = line.product_uom_qty
        second = order._create_invoices()
        self.assertNotEqual(first, second)
        targets = (first | second).invoice_line_ids.filtered(
            lambda line: source in line.sale_line_ids
        )
        self.env.flush_all()
        self.assertEqual(len(targets), 2)
        for line in targets:
            self.assertAlmostEqual(line.quantity, 1)
            self.assertAlmostEqual(line.fiscal_quantity, 10)
            self.assertAlmostEqual(line.fiscal_price, 50)
        self.assertAlmostEqual(sum(targets.mapped("fiscal_quantity")), 20)
        self.assertAlmostEqual(sum(targets.mapped("icms_value")), expected_icms, 2)
        self.assertAlmostEqual(
            sum(targets.mapped("fiscal_amount_total")), expected_total, 2
        )
        self.assertAlmostEqual(source.qty_to_invoice, 0)
        self.assertAlmostEqual(source.qty_invoiced, 2)
        for invoice in first | second:
            self.assertAlmostEqual(sum(invoice.line_ids.mapped("balance")), 0, 2)

    def test_fiscal_uom_conversion_within_same_category(self):
        order, source = self._order()
        unit = self.env.ref("uom.product_uom_unit")
        dozen = self.env.ref("uom.product_uom_dozen")
        source.write({"product_uom_qty": 24, "price_unit": 500})
        self.env.flush_all()
        source.write({"uot_id": unit.id, "fiscal_quantity": 240, "fiscal_price": 50})
        self.env.flush_all()
        expected_icms = source.icms_value / 2
        order.action_confirm()
        invoice, target = self._invoice_from_source(
            order,
            source,
            quantity=12,
            uot_id=dozen.id,
            fiscal_quantity=10,
            fiscal_price=600,
        )
        self.assertEqual(target.uot_id, dozen)
        self.assertAlmostEqual(target.fiscal_quantity, 10)
        self.assertAlmostEqual(target.fiscal_price, 600)
        self.assertAlmostEqual(target.icms_value, expected_icms, 2)
        self.assertGreater(invoice.amount_total, 0)

    def test_grouped_sources_with_same_conversion_are_accepted(self):
        order, source = self._order()
        other = source.copy({"order_id": order.id})
        self.env.flush_all()
        (source | other).write({"fiscal_quantity": 20, "fiscal_price": 50})
        self.env.flush_all()
        expected_icms = sum((source | other).mapped("icms_value"))
        order.action_confirm()
        invoice, target = self._invoice_from_source(
            order, source, quantity=4, sale_line_ids=[(6, 0, (source | other).ids)]
        )
        self.assertAlmostEqual(target.fiscal_quantity, 40)
        self.assertAlmostEqual(target.fiscal_price, 50)
        self.assertAlmostEqual(target.icms_value, expected_icms, 2)
        self.assertGreater(invoice.amount_total, 0)

    def _assert_excluded(self, target):
        names = (
            "quantity",
            "fiscal_quantity",
            "fiscal_price",
            "icms_base",
            "icms_value",
        )
        self.env.flush_all()
        before = {name: target[name] for name in names}
        with patch.object(
            type(target),
            "_source_fiscal_quantity",
            side_effect=AssertionError("excluded line recomputed"),
        ):
            with patch.object(logging.getLogger(LOGGER), "log") as log:
                target._mark_stale_fiscal_taxes_for_recompute()
                self.env.flush_all()
        log.assert_not_called()
        self.assertEqual({name: target[name] for name in names}, before)

    def test_imported_document_is_excluded_from_recompute(self):
        order, source = self._order()
        order.action_confirm()
        invoice, target = self._invoice_from_source(order, source)
        invoice.fiscal_document_id.imported_document = True
        self._assert_excluded(target)

    def test_refund_is_excluded_from_recompute(self):
        order, source = self._order()
        order.action_confirm()
        invoice, target = self._invoice_from_source(order, source)
        invoice.move_type = "out_refund"
        self._assert_excluded(target)

    def test_invoice_without_order_is_excluded_from_recompute(self):
        order, source = self._order()
        order.action_confirm()
        invoice, target = self._invoice_from_source(order, source)
        target.sale_line_ids = False
        self._assert_excluded(target)
