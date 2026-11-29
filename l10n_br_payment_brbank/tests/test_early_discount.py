# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from decimal import Decimal

from brbank import StatusCanonico

from odoo.tests import tagged

from .common import BrbankTransactionCase, in_days


@tagged("post_install", "-at_install")
class TestBrbankEarlyDiscount(BrbankTransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.early_term = cls.env["account.payment.term"].create(
            {
                "name": "2/15 net 30",
                "early_discount": True,
                "discount_percentage": 2.0,
                "discount_days": 15,
                "line_ids": [
                    (0, 0, {"value": "percent", "value_amount": 100.0, "nb_days": 30})
                ],
            }
        )
        cls.discount_account = cls.env["account.account"].create(
            {"code": "BRB.DSC", "name": "Discount", "account_type": "expense"}
        )

    def _early_invoice(self, **values):
        invoice = self._create_invoice(amount=300.0, post=False)
        invoice.invoice_payment_term_id = self.early_term
        invoice.write(values)
        invoice.action_post()
        return invoice

    def test_title_carries_the_early_discount(self):
        invoice = self._early_invoice()
        tx = self._brbank_txs(invoice)
        self.assertEqual(len(tx), 1)
        fees = tx._brbank_prepare_titulo().encargos
        self.assertEqual(fees.desconto_percentual, Decimal("2"))
        # invoice dated 5 days ago, discount for 15 days, due in 25 days
        self.assertEqual(fees.desconto_dias_antes, 15)
        self.assertEqual(fees.multa_percentual, Decimal("2"))
        self.assertEqual(fees.juros_mensal_percentual, Decimal("1"))
        self.assertEqual(tx.state, "authorized")

    def test_discount_limit_date_is_kept(self):
        tx = self._brbank_txs(self._early_invoice())
        titulo = tx._brbank_prepare_titulo()
        limit = titulo.vencimento.toordinal() - titulo.encargos.desconto_dias_antes
        self.assertEqual(limit, tx.move_line_id.discount_date.toordinal())

    def test_term_without_early_discount_sends_none(self):
        invoice = self._create_invoice()
        for tx in self._brbank_txs(invoice):
            fees = tx._brbank_prepare_titulo().encargos
            self.assertIsNone(fees.desconto_percentual)
            self.assertIsNone(fees.desconto_dias_antes)

    def test_waived_fees_send_no_discount(self):
        tx = self._brbank_txs(self._early_invoice())
        tx.brbank_waive_fees = True
        fees = tx._brbank_prepare_titulo().encargos
        self.assertIsNone(fees.desconto_percentual)
        self.assertIsNone(fees.multa_percentual)

    def test_discount_after_the_due_date_is_not_sent(self):
        tx = self._brbank_txs(self._early_invoice())
        tx.move_line_id.discount_date = in_days(40)
        self.assertIsNone(tx._brbank_prepare_titulo().encargos.desconto_percentual)

    def test_expired_discount_is_not_sent(self):
        tx = self._brbank_txs(self._early_invoice())
        tx.move_line_id.discount_date = in_days(-1)
        self.assertIsNone(tx._brbank_prepare_titulo().encargos.desconto_percentual)

    def _pay_reported(self, tx, paid, paid_on, limit):
        """The bank reports `paid` on `paid_on`; the discount limit is `limit`."""
        tx.move_line_id.discount_date = limit
        self._bank_title(tx)["data_pagamento"] = paid_on
        self._set_bank_status(tx, StatusCanonico.LIQUIDADO, Decimal(paid))
        tx._brbank_sync_from_bank()

    def test_payment_with_the_discount_is_settled_by_core(self):
        invoice = self._early_invoice()
        tx = self._brbank_txs(invoice)
        self._set_bank_status(tx, StatusCanonico.LIQUIDADO, Decimal("294.00"))
        tx._brbank_sync_from_bank()
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.payment_id.amount, 294.0)
        self.assertIn(6.0, tx.payment_id.move_id.line_ids.mapped("debit"))
        self.assertTrue(tx.move_line_id.reconciled)
        self.assertEqual(invoice.payment_state, "paid")

    def test_payment_inside_the_window_reported_late_is_settled(self):
        """Core no longer offers the discount, but the bank paid within it."""
        self.payment_mode.boleto_discount_account_id = self.discount_account
        invoice = self._early_invoice()
        tx = self._brbank_txs(invoice)
        self._pay_reported(tx, "294.00", in_days(-2), in_days(-1))
        self.assertEqual(tx.state, "done")
        written_off = tx.payment_id.move_id.line_ids.filtered(
            lambda line: line.account_id == self.discount_account
        )
        self.assertEqual(written_off.debit, 6.0)
        self.assertTrue(tx.move_line_id.reconciled)
        self.assertEqual(invoice.payment_state, "paid")

    def test_payment_after_the_discount_date_stays_open(self):
        self.payment_mode.boleto_discount_account_id = self.discount_account
        invoice = self._early_invoice()
        tx = self._brbank_txs(invoice)
        self._pay_reported(tx, "294.00", in_days(0), in_days(-1))
        self.assertEqual(tx.state, "done")
        self.assertFalse(tx.move_line_id.reconciled)
        self.assertAlmostEqual(invoice.amount_residual, 6.0)
