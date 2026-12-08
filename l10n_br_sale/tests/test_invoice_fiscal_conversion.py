# Copyright 2026 Falker
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import logging
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .test_l10n_br_sale import L10nBrSaleBaseTest

LOGGER = "odoo.addons.l10n_br_account.models.account_move_line"


@tagged("post_install", "-at_install")
class TestInvoiceFiscalConversion(L10nBrSaleBaseTest, TransactionCase):
    __test__ = True

    company_ref = "l10n_br_base.empresa_lucro_presumido"
    so_products_ref = "l10n_br_sale.lc_so_only_products"
    so_services_ref = "l10n_br_sale.lc_so_only_services"
    so_product_service_ref = "l10n_br_sale.lc_so_product_service"

    def _invoice_with_conversion(self, partial):
        order, source = self._order()
        lines = order.order_line.filtered(lambda line: not line.display_type)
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

    def _order(self):
        self._change_user_company(self.company)
        source = self.so_products.order_line.filtered(
            lambda line: not line.display_type
        ).sorted("id")[:1]
        self.env.flush_all()
        return self.so_products, source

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

    def test_full_invoice_keeps_manual_fiscal_conversion(self):
        self._invoice_with_conversion(partial=False)

    def test_partial_invoice_scales_manual_fiscal_conversion(self):
        self._invoice_with_conversion(partial=True)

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
        expected_base, expected_icms = source.icms_base, source.icms_value
        currency = source.currency_id
        manual_base = currency.round(expected_base * 0.9)
        manual_icms = currency.round(expected_icms * 1.25)
        self.assertNotEqual(manual_base, currency.round(expected_base))
        self.assertNotEqual(manual_icms, currency.round(expected_icms))
        source.write({"icms_base": manual_base, "icms_value": manual_icms})
        self.env.flush_all()
        self.assertAlmostEqual(source.icms_base, manual_base, 2)
        self.assertAlmostEqual(source.icms_value, manual_icms, 2)
        order.action_confirm()
        invoice, target = self._invoice_from_source(order, source)
        self.assertAlmostEqual(target.fiscal_quantity, 20)
        self.assertAlmostEqual(target.fiscal_price, 50)
        self.assertAlmostEqual(target.icms_base, expected_base, 2)
        self.assertAlmostEqual(target.icms_value, expected_icms, 2)
        self.assertAlmostEqual(source.icms_base, manual_base, 2)
        self.assertAlmostEqual(source.icms_value, manual_icms, 2)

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

    def test_full_invoice_changed_taxes_warn_with_identifiers_and_amounts(self):
        order, source = self._order()
        source.write({"fiscal_quantity": 20, "fiscal_price": 50})
        self.env.flush_all()
        currency = source.currency_id
        expected_base = currency.round(source.icms_base)
        expected_icms = currency.round(source.icms_value)
        manual_base = currency.round(expected_base * 0.9)
        manual_icms = currency.round(expected_icms * 1.25)
        self.assertNotEqual(manual_base, expected_base)
        self.assertNotEqual(manual_icms, expected_icms)
        source.write({"icms_base": manual_base, "icms_value": manual_icms})
        order.action_confirm()
        with self.assertLogs(LOGGER, level=logging.WARNING) as captured:
            invoice, target = self._invoice_from_source(order, source)
        record = next(
            record for record in captured.records if record.args["line_id"] == target.id
        )
        self.assertEqual(record.levelno, logging.WARNING)
        data = record.args
        self.assertEqual(data["reason"], "source_tax_values_changed")
        self.assertEqual(data["move_id"], invoice.id)
        self.assertEqual(data["sources"][0]["order_id"], order.id)
        self.assertEqual(data["sources"][0]["line_id"], source.id)
        self.assertEqual(data["before"]["icms_base"], manual_base)
        self.assertEqual(data["before"]["icms_value"], manual_icms)
        self.assertEqual(data["after"]["icms_base"], expected_base)
        self.assertEqual(data["after"]["icms_value"], expected_icms)
        self.assertEqual(data["quantity"], 2)
        self.assertEqual(data["fiscal_quantity_after"], 20)
        self.assertEqual(source.icms_value, manual_icms)

    def test_partial_invoice_differences_are_debug_only(self):
        order, source = self._order()
        source.write({"fiscal_quantity": 20, "fiscal_price": 50})
        self.env.flush_all()
        expected_icms = source.currency_id.round(source.icms_value * 0.75)
        order.action_confirm()
        with self.assertLogs(LOGGER, level=logging.DEBUG) as captured:
            invoice, target = self._invoice_from_source(order, source, quantity=1.5)
        records = [
            record for record in captured.records if record.args["line_id"] == target.id
        ]
        self.assertTrue(records)
        self.assertTrue(all(record.levelno == logging.DEBUG for record in records))
        self.assertEqual(records[0].args["sources"][0]["quantity"], 2)
        self.assertEqual(records[0].args["quantity"], 1.5)
        self.assertEqual(records[0].args["fiscal_quantity_after"], 15)
        self.assertAlmostEqual(target.icms_value, expected_icms, 2)

    def test_unchanged_full_invoice_does_not_warn(self):
        order, source = self._order()
        order.action_confirm()
        with patch.object(logging.getLogger(LOGGER), "log") as log:
            self._invoice_from_source(order, source)
        self.assertFalse(
            any(call.args[0] >= logging.WARNING for call in log.call_args_list)
        )

    def test_log_comparison_respects_currency_rounding(self):
        order, source = self._order()
        order.action_confirm()
        invoice, target = self._invoice_from_source(order, source)
        self.assertEqual(invoice.currency_id.rounding, 0.01)
        self.assertFalse(
            target._fiscal_recompute_log_differences(
                {"icms_value": 10.004}, {"icms_value": 10.0}
            )
        )
        self.assertEqual(
            target._fiscal_recompute_log_differences(
                {"icms_value": 10.006}, {"icms_value": 10.0}
            ),
            {"icms_value": (10.01, 10.0)},
        )

    def test_unusable_source_conversion_warns_without_blocking_invoice(self):
        order, source = self._order()
        expected_icms = source.currency_id.round(source.icms_value / 2)
        self.assertGreater(expected_icms, 0)
        source.fiscal_quantity = 0
        order.action_confirm()
        with self.assertLogs(LOGGER, level=logging.WARNING) as captured:
            invoice, target = self._invoice_from_source(
                order, source, quantity=1, fiscal_quantity=1
            )
        record = next(
            record for record in captured.records if record.args["line_id"] == target.id
        )
        self.assertEqual(record.args["reason"], "source_conversion_not_applied")
        self.assertEqual(record.args["sources"][0]["fiscal_quantity"], 0)
        self.assertEqual(record.args["fiscal_quantity_after"], 1)
        self.assertAlmostEqual(target.icms_value, expected_icms, 2)
        self.assertGreater(invoice.amount_total, 0)
