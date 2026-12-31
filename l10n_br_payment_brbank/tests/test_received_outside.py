# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""A boleto marked as received at the bank: no money went through it."""

from decimal import Decimal
from unittest import skipUnless

from brbank import CanalLiquidacao, StatusCanonico

from odoo.tests import tagged

from .common import BrbankTransactionCase
from .fake_bank import OUTSIDE_THE_BANK


@tagged("post_install", "-at_install")
@skipUnless(OUTSIDE_THE_BANK, "brbank older than 0.0.27 reports it as paid at the bank")
class TestReceivedOutside(BrbankTransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.outside_journal = cls.env["account.journal"].create(
            {"name": "Outside the Bank", "code": "OUTB", "type": "cash"}
        )

    def setUp(self):
        super().setUp()
        self.invoice = self._create_invoice()
        self.txs = self._brbank_txs(self.invoice)
        self.tx = self.txs[0]
        self.installment = self.tx.move_line_id

    def _mark_as_received(self, tx=None, paid=None, channel=OUTSIDE_THE_BANK):
        tx = tx or self.tx
        self._set_bank_status(tx, StatusCanonico.LIQUIDADO, paid)
        self._bank_title(tx)["canal"] = channel

    def _sync(self, **kwargs):
        self._mark_as_received(**kwargs)
        self.tx._brbank_sync_from_bank()

    def _messages(self):
        return " ".join(self.invoice.message_ids.mapped(lambda m: m.body or ""))

    def test_payment_in_its_own_journal(self):
        self.provider.brbank_outside_journal_id = self.outside_journal
        self._sync()
        payment = self.tx.payment_id
        self.assertEqual(self.tx.state, "done")
        self.assertTrue(self.tx.brbank_received_outside)
        self.assertEqual(payment.journal_id, self.outside_journal)
        self.assertNotEqual(payment.journal_id, self.provider.journal_id)
        self.assertEqual(payment.payment_method_line_id.code, "manual")
        self.assertEqual(payment.amount, self.tx.amount)
        self.assertTrue(self.installment.reconciled)
        self.assertFalse((self.txs - self.tx).move_line_id.filtered("reconciled"))
        self.assertIn("Outside the Bank", self._messages())
        self.assertFalse(self.invoice.activity_ids)
        self.tx._brbank_sync_from_bank()
        self.assertEqual(self.tx.payment_id, payment)

    def test_amount_the_bank_reports(self):
        self.provider.brbank_outside_journal_id = self.outside_journal
        self._sync(paid=Decimal("100.00"))
        self.assertEqual(self.tx.payment_id.amount, 100.0)
        self.assertEqual(self.tx.payment_id.journal_id, self.outside_journal)
        self.assertEqual(self.installment.amount_residual, 200.0)

    def test_no_journal_asks_a_person(self):
        self._sync()
        self.assertEqual(self.tx.state, "cancel")
        self.assertFalse(self.tx.payment_id)
        self.assertFalse(self.installment.reconciled)
        self.assertEqual(self.invoice.payment_state, "not_paid")
        self.assertIn("marked as received", self._messages())
        self.assertEqual(len(self.invoice.activity_ids), 1)
        self.env["payment.transaction"]._cron_brbank_reconcile()
        self.assertEqual(len(self.invoice.activity_ids), 1)

    def test_installment_already_settled(self):
        """The payment was registered in Odoo, and the boleto marked at the bank."""
        self.provider.brbank_outside_journal_id = self.outside_journal
        self._mark_as_received()
        wizard = (
            self.env["account.payment.register"]
            .with_context(
                active_model="account.move.line", active_ids=self.installment.ids
            )
            .create({"journal_id": self.bank_journal.id})
        )
        payment = wizard._create_payments()
        self.assertTrue(self.installment.reconciled)
        self.env["payment.transaction"]._cron_brbank_reconcile()
        self.assertEqual(self.tx.state, "cancel")
        self.assertFalse(self.tx.payment_id)
        self.assertEqual(
            self.installment.matched_credit_ids.credit_move_id.payment_id, payment
        )
        self.assertNotIn("paid twice", self._messages())
        self.assertFalse(self.invoice.activity_ids)

    def test_paid_through_the_bank_keeps_its_journal(self):
        self.provider.brbank_outside_journal_id = self.outside_journal
        self._sync(channel=CanalLiquidacao.PIX)
        self.assertEqual(self.tx.state, "done")
        self.assertFalse(self.tx.brbank_received_outside)
        self.assertEqual(self.tx.payment_id.journal_id, self.provider.journal_id)
