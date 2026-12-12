# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Boleto of an invoice in another currency: the bank title is in the company
currency, at the rate of the invoice (kmee/brbank#38)."""

from decimal import Decimal

from brbank import StatusCanonico

from odoo import Command
from odoo.tests import tagged

from .common import BrbankTransactionCase, in_days

INVOICE_RATE = 5.55
TODAY_RATE = 6.0


@tagged("post_install", "-at_install")
class TestForeignCurrency(BrbankTransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        company = cls.env.company
        cls.company_currency = company.currency_id
        cls.foreign = cls.env.ref("base.USD")
        if cls.foreign == cls.company_currency:
            cls.foreign = cls.env.ref("base.EUR")
        cls.foreign.active = True
        cls.foreign.rate_ids.unlink()
        # The invoice date takes one rate, the payment (today) another: a boleto
        # paid in full must still settle the installment in full.
        cls.env["res.currency.rate"].create(
            [
                {
                    "currency_id": cls.foreign.id,
                    "company_id": company.id,
                    "name": in_days(-30),
                    "rate": 1 / INVOICE_RATE,
                },
                {
                    "currency_id": cls.foreign.id,
                    "company_id": company.id,
                    "name": in_days(0),
                    "rate": 1 / TODAY_RATE,
                },
            ]
        )
        cls.provider.brbank_rebate_account_id = cls.env["account.account"].create(
            {"name": "Abatimentos", "code": "399002", "account_type": "expense"}
        )

    def _create_foreign_invoice(self, amount=1000.0):
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "currency_id": self.foreign.id,
                "invoice_date": in_days(-5),
                "invoice_payment_term_id": self.payment_term.id,
                "payment_mode_id": self.payment_mode.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "name": "Servico",
                            "quantity": 1,
                            "price_unit": amount,
                            "tax_ids": [Command.clear()],
                        }
                    )
                ],
            }
        )
        invoice.action_post()
        return invoice

    def _pay(self, tx, amount):
        self._set_bank_status(tx, StatusCanonico.LIQUIDADO, Decimal(amount))
        tx._brbank_sync_from_bank()

    def test_transaction_in_company_currency(self):
        invoice = self._create_foreign_invoice()
        txs = self._brbank_txs(invoice)
        self.assertEqual(len(txs), 3)
        self.assertEqual(txs.currency_id, self.company_currency)
        # 300 / 300 / 400 in the invoice currency, at 5.55.
        self.assertEqual(txs.mapped("amount"), [1665.0, 1665.0, 2220.0])
        self.assertEqual(
            txs.mapped("amount"),
            [
                abs(line.amount_residual)
                for line in invoice.due_line_ids.sorted("date_maturity")
            ],
        )

    def test_title_amount_in_company_currency(self):
        invoice = self._create_foreign_invoice()
        first = self._brbank_txs(invoice)[0]
        self.assertEqual(self._bank_title(first)["valor"], Decimal("1665.00"))
        self.assertEqual(first._brbank_prepare_titulo().valor, Decimal("1665.00"))

    def test_actions_show_the_open_amount_in_company_currency(self):
        invoice = self._create_foreign_invoice()
        tx = self._brbank_txs(invoice)[0]
        action = tx.move_line_id.action_brbank_boleto_actions()
        wizard = self.env[action["res_model"]].browse(action["res_id"])
        self.assertEqual(wizard.currency_id, self.company_currency)
        self.assertEqual(wizard.current_amount, 1665.0)
        self.assertEqual(wizard.open_amount, 1665.0)

    def test_paid_in_full_settles_the_installment(self):
        invoice = self._create_foreign_invoice()
        first = self._brbank_txs(invoice)[0]
        line = first.move_line_id
        self._pay(first, "1665.00")
        self.assertEqual(first.state, "done")
        payment = first.payment_id
        self.assertEqual(payment.currency_id, self.company_currency)
        self.assertEqual(payment.amount, 1665.0)
        self.assertTrue(line.reconciled)
        self.assertEqual(line.amount_residual_currency, 0.0)
        self.assertEqual(line.amount_residual, 0.0)
        # Paid at the rate of the invoice: no exchange difference.
        self.assertFalse(line.matched_credit_ids.exchange_move_id)
        self.assertAlmostEqual(invoice.amount_residual, 700.0)

    def test_every_installment_paid_closes_the_invoice(self):
        invoice = self._create_foreign_invoice()
        for tx, paid in zip(
            self._brbank_txs(invoice), ("1665.00", "1665.00", "2220.00"), strict=True
        ):
            self._pay(tx, paid)
        self.assertTrue(all(invoice.due_line_ids.mapped("reconciled")))
        self.assertTrue(invoice.currency_id.is_zero(invoice.amount_residual))
        self.assertIn(invoice.payment_state, ("paid", "in_payment"))

    def test_partial_payment_keeps_the_rest_open(self):
        invoice = self._create_foreign_invoice()
        first = self._brbank_txs(invoice)[0]
        line = first.move_line_id
        self._pay(first, "832.50")
        self.assertFalse(line.reconciled)
        self.assertAlmostEqual(line.amount_residual, 832.5)
        self.assertAlmostEqual(line.amount_residual_currency, 150.0)

    def test_rebate_on_foreign_invoice(self):
        invoice = self._create_foreign_invoice()
        tx = self._brbank_txs(invoice)[0]
        line = tx.move_line_id
        # Above the 300 of the invoice currency, below the 1665 of the boleto.
        instruction = self.env["l10n_br.boleto.instruction"].create(
            {"transaction_id": tx.id, "command": "abatimento", "amount": 500.0}
        )
        self.assertEqual(instruction.currency_id, self.company_currency)
        instruction.action_send()
        self.assertEqual(instruction.state, "done")
        credit_note = line.matched_credit_ids.credit_move_id.move_id
        self.assertEqual(credit_note.move_type, "out_refund")
        self.assertEqual(credit_note.currency_id, self.company_currency)
        self.assertEqual(credit_note.amount_total, 500.0)
        self.assertEqual(credit_note.payment_state, "paid")
        self.assertEqual(tx.amount, 1165.0)
        self.assertAlmostEqual(line.amount_residual, 1165.0)
        # 500 / 5.55 = 90.09 of the invoice currency.
        self.assertAlmostEqual(line.amount_residual_currency, 209.91)
        self.assertFalse(line.matched_credit_ids.exchange_move_id)
        # The customer pays the reduced title: the installment closes.
        self._pay(tx, "1165.00")
        self.assertTrue(line.reconciled)
        self.assertAlmostEqual(invoice.amount_residual, 700.0)

    def test_company_currency_invoice_unchanged(self):
        invoice = self._create_invoice()
        txs = self._brbank_txs(invoice)
        self.assertEqual(txs.currency_id, invoice.currency_id)
        self.assertEqual(txs.mapped("amount"), [300.0, 300.0, 400.0])
        self.assertEqual(self._bank_title(txs[0])["valor"], Decimal("300.00"))
