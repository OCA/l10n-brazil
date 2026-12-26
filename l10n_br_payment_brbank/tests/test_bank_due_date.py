# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The due date of a boleto changed at the bank, on its site or app."""

import base64
from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

from brbank import StatusCanonico

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_br_payment_brbank.models import payment_transaction

from .common import BrbankTransactionCase, in_days
from .fake_bank import RETURNS_DUE_DATE


@tagged("post_install", "-at_install")
@skipUnless(RETURNS_DUE_DATE, "brbank older than 0.0.26 does not return the due date")
class TestBankDueDate(BrbankTransactionCase):
    def setUp(self):
        super().setUp()
        self.new_date = in_days(120)
        self.invoice = self._create_invoice()
        self.txs = self._brbank_txs(self.invoice)
        self.tx = self.txs[2]
        self.old_date = self.tx.due_date
        self.tx.boleto_pdf = base64.b64encode(b"%PDF-1.4 old due date")

    def _set_bank_due_date(self, new_date):
        self.bank["titles"][self.tx.provider_reference]["vencimento"] = new_date

    def _notices(self):
        return self.invoice.message_ids.filtered(
            lambda m: "was changed at the bank" in (m.body or "")
        )

    def test_same_date_changes_nothing(self):
        pdf = self.tx.boleto_pdf
        self.tx._brbank_sync_from_bank()
        self.assertEqual(self.tx.due_date, self.old_date)
        self.assertEqual(self.tx.boleto_pdf, pdf)
        self.assertFalse(self._notices())

    def test_new_date_reaches_the_installment(self):
        others = (self.txs - self.tx).move_line_id
        dates = others.mapped("date_maturity")
        self._set_bank_due_date(self.new_date)
        self.tx._brbank_sync_from_bank()
        self.assertEqual(self.tx.due_date, self.new_date)
        self.assertEqual(self.tx.move_line_id.date_maturity, self.new_date)
        self.assertEqual(self.invoice.invoice_date_due, self.new_date)
        self.assertEqual(others.mapped("date_maturity"), dates)
        self.assertEqual(self.tx.state, "authorized")
        # The next print fetches the PDF with the new date.
        self.assertFalse(self.tx.boleto_pdf)
        self.assertIn(self.tx.reference, self._notices().body)
        # The next check finds the same date: one notice only.
        self.tx._brbank_sync_from_bank()
        self.assertEqual(len(self._notices()), 1)

    def test_paid_after_the_change(self):
        self._set_bank_due_date(self.new_date)
        self._set_bank_status(
            self.tx, StatusCanonico.LIQUIDADO, Decimal(f"{self.tx.amount:.2f}")
        )
        self.tx._brbank_sync_from_bank()
        self.assertEqual(self.tx.state, "done")
        self.assertEqual(self.tx.due_date, self.new_date)
        self.assertTrue(self.tx.move_line_id.reconciled)

    def test_written_off_keeps_the_date(self):
        self._set_bank_due_date(self.new_date)
        self._set_bank_status(self.tx, StatusCanonico.BAIXADO)
        self.tx._brbank_sync_from_bank()
        self.assertEqual(self.tx.state, "cancel")
        self.assertEqual(self.tx.due_date, self.old_date)
        self.assertEqual(self.tx.move_line_id.date_maturity, self.old_date)

    def test_extension_the_bank_is_still_applying(self):
        """A title read before the bank applies the extension shows the old date."""
        self.env["l10n_br.boleto.instruction"].create(
            {
                "transaction_id": self.tx.id,
                "command": "prorrogacao",
                "new_due_date": self.new_date,
            }
        ).action_send()
        self._set_bank_due_date(self.old_date)
        self.tx._brbank_sync_from_bank()
        self.assertEqual(self.tx.due_date, self.new_date)
        self.assertEqual(self.tx.move_line_id.date_maturity, self.new_date)
        # Long after it, the date of the bank is the one the customer pays by.
        with patch.object(
            payment_transaction, "DUE_DATE_SETTLING", timedelta(minutes=-1)
        ):
            self.tx._brbank_sync_from_bank()
        self.assertEqual(self.tx.due_date, self.old_date)
        self.assertEqual(self.tx.move_line_id.date_maturity, self.old_date)

    def test_installment_that_refuses_the_date(self):
        """The payment in the same answer is still recorded, and a person is told."""
        self._set_bank_due_date(self.new_date)
        self._set_bank_status(
            self.tx, StatusCanonico.LIQUIDADO, Decimal(f"{self.tx.amount:.2f}")
        )
        with patch.object(
            type(self.env["account.move.line"]),
            "_brbank_set_due_date",
            side_effect=UserError("locked"),
        ):
            self.tx._brbank_sync_from_bank()
        self.assertEqual(self.tx.state, "done")
        self.assertIn("locked", self._notices().body)
        self.assertTrue(self.invoice.activity_ids)
