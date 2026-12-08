# Copyright 2026 Falker
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import logging
from unittest.mock import patch

from odoo.tests import TransactionCase, tagged

from .common_fiscal_invoice import FiscalInvoiceTestMixin

LOGGER = "odoo.addons.l10n_br_account.models.account_move_line"


@tagged("post_install", "-at_install")
class TestInvoiceFiscalRecomputeLogging(FiscalInvoiceTestMixin, TransactionCase):
    def test_full_invoice_changed_taxes_warn_with_identifiers_and_amounts(self):
        order, source = self._order()
        source.write({"fiscal_quantity": 20, "fiscal_price": 50})
        self.env.flush_all()
        source.write({"icms_base": 900, "icms_value": 162})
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
        self.assertEqual(data["before"]["icms_base"], 900)
        self.assertEqual(data["before"]["icms_value"], 162)
        self.assertEqual(data["after"]["icms_base"], 1032.50)
        self.assertEqual(data["after"]["icms_value"], 123.90)
        self.assertEqual(data["quantity"], 2)
        self.assertEqual(data["fiscal_quantity_after"], 20)
        self.assertEqual(source.icms_value, 162)

    def test_partial_invoice_differences_are_debug_only(self):
        order, source = self._order()
        source.write({"fiscal_quantity": 20, "fiscal_price": 50})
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
        self.assertAlmostEqual(target.icms_value, 92.93, 2)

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
        self.assertAlmostEqual(target.icms_value, 61.95, 2)
        self.assertGreater(invoice.amount_total, 0)
