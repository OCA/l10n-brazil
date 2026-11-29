# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import date
from unittest import SkipTest
from unittest.mock import patch

from odoo.tests.common import TransactionCase, tagged

PAID_DATE = (
    "odoo.addons.l10n_br_payment.models.payment_transaction."
    "PaymentTransaction._boleto_paid_date"
)


@tagged("post_install", "-at_install")
class TestBoletoSettlement(TransactionCase):
    """A boleto paid with a different amount: interest, discount or left open."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        company = cls.env.company
        if not company.chart_template:
            raise SkipTest("The test company needs a chart of accounts.")
        cls.journal = cls.env["account.journal"].search(
            [("type", "=", "bank"), ("company_id", "=", company.id)], limit=1
        )
        cls.method_line = cls.journal.inbound_payment_method_line_ids[:1]
        cls.provider = cls.env["payment.provider"].create(
            {"name": "Boleto test", "code": "none", "state": "test"}
        )
        Account = cls.env["account.account"]
        cls.interest_account = Account.create(
            {"code": "STL.INT", "name": "Interest", "account_type": "income_other"}
        )
        cls.discount_account = Account.create(
            {"code": "STL.DSC", "name": "Discount", "account_type": "expense"}
        )
        cls.mode = cls.env["account.payment.mode"].create(
            {
                "name": "Boleto settlement",
                "bank_account_link": "fixed",
                "fixed_journal_id": cls.journal.id,
                "payment_method_id": cls.env.ref(
                    "account.account_payment_method_manual_in"
                ).id,
                "payment_boleto_penalty": 0.02,
                "payment_boleto_interest": 0.01,
            }
        )
        cls.partner = cls.env["res.partner"].create({"name": "Settlement Customer"})
        installments = cls.env["account.payment.term"].create(
            {
                "name": "30/60",
                "line_ids": [
                    (0, 0, {"value": "percent", "value_amount": 50.0, "nb_days": 30}),
                    (0, 0, {"value": "percent", "value_amount": 50.0, "nb_days": 60}),
                ],
            }
        )
        cls.early_term = cls.env["account.payment.term"].create(
            {
                "name": "2/10 net 30",
                "early_discount": True,
                "discount_percentage": 2.0,
                "discount_days": 10,
                "line_ids": [(0, 0, {"value": "percent", "value_amount": 100.0})],
            }
        )
        cls.invoice = cls._invoice(installments, 200.0)
        cls.first = cls.invoice.due_line_ids.sorted("date_maturity")[0]
        cls.early_invoice = cls._invoice(cls.early_term, 100.0)
        cls.early = cls.early_invoice.due_line_ids

    @classmethod
    def _invoice(cls, term, price):
        invoice = cls.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": cls.partner.id,
                "invoice_date": "2026-01-05",
                "invoice_payment_term_id": term.id,
                "payment_mode_id": cls.mode.id,
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Service",
                            "quantity": 1,
                            "price_unit": price,
                            "tax_ids": [(6, 0, [])],
                        },
                    )
                ],
            }
        )
        invoice.action_post()
        return invoice

    def _pay(self, installment, amount, paid_on):
        tx = self.env["payment.transaction"].create(
            {
                "reference": f"settle-{installment.id}-{amount}",
                "provider_id": self.provider.id,
                "amount": amount,
                "currency_id": installment.currency_id.id,
                "partner_id": self.partner.id,
                "payment_method_id": self.env.ref("payment.payment_method_boleto").id,
                "operation": "offline",
                "is_boleto_payment": True,
                "due_date": installment.date_maturity,
                "move_line_id": installment.id,
                "invoice_ids": [(6, 0, installment.move_id.ids)],
            }
        )
        tx._set_done()
        with patch(PAID_DATE, return_value=paid_on):
            return tx._create_payment(payment_method_line_id=self.method_line.id)

    def _write_off(self, payment, account):
        return payment.move_id.line_ids.filtered(
            lambda line: line.account_id == account
        )

    def test_interest_after_due_date_is_income(self):
        self.mode.boleto_interest_account_id = self.interest_account
        payment = self._pay(self.first, 103.0, date(2026, 2, 14))
        line = self._write_off(payment, self.interest_account)
        self.assertEqual(line.credit, 3.0)
        self.assertTrue(self.first.reconciled)
        self.assertEqual(self.invoice.amount_residual, 100.0)
        self.assertEqual(payment.amount, 103.0)

    def test_interest_below_the_ceiling(self):
        self.mode.boleto_interest_account_id = self.interest_account
        payment = self._pay(self.first, 100.5, date(2026, 2, 14))
        self.assertEqual(self._write_off(payment, self.interest_account).credit, 0.5)
        self.assertTrue(self.first.reconciled)

    def test_excess_above_the_charges_stays_open(self):
        self.mode.boleto_interest_account_id = self.interest_account
        payment = self._pay(self.first, 110.0, date(2026, 2, 14))
        self.assertFalse(self._write_off(payment, self.interest_account))
        self.assertTrue(self.first.reconciled)
        self.assertEqual(self.invoice.amount_residual, 100.0)

    def test_excess_paid_on_time_stays_open(self):
        self.mode.boleto_interest_account_id = self.interest_account
        payment = self._pay(self.first, 103.0, date(2026, 2, 4))
        self.assertFalse(self._write_off(payment, self.interest_account))

    def test_excess_without_interest_account_stays_open(self):
        payment = self._pay(self.first, 103.0, date(2026, 2, 14))
        self.assertFalse(self._write_off(payment, self.interest_account))
        counterpart = payment.move_id.line_ids.filtered(
            lambda line: line.account_id == payment.destination_account_id
        )
        self.assertEqual(counterpart.amount_residual, -3.0)

    def test_exact_amount_has_no_adjustment(self):
        self.mode.boleto_interest_account_id = self.interest_account
        payment = self._pay(self.first, 100.0, date(2026, 2, 14))
        self.assertEqual(len(payment.move_id.line_ids), 2)
        self.assertTrue(self.first.reconciled)

    def test_discount_within_the_term_is_granted(self):
        self.mode.boleto_discount_account_id = self.discount_account
        payment = self._pay(self.early, 98.0, date(2026, 1, 10))
        line = self._write_off(payment, self.discount_account)
        self.assertEqual(line.debit, 2.0)
        self.assertTrue(self.early.reconciled)
        self.assertEqual(self.early_invoice.payment_state, "paid")

    def test_discount_falls_back_to_the_company_account(self):
        company = self.env.company
        company.account_journal_early_pay_discount_loss_account_id = (
            self.discount_account
        )
        payment = self._pay(self.early, 98.0, date(2026, 1, 15))
        self.assertEqual(self._write_off(payment, self.discount_account).debit, 2.0)
        self.assertTrue(self.early.reconciled)

    def test_smaller_amount_after_the_discount_date_stays_open(self):
        self.mode.boleto_discount_account_id = self.discount_account
        payment = self._pay(self.early, 98.0, date(2026, 1, 16))
        self.assertFalse(self._write_off(payment, self.discount_account))
        self.assertFalse(self.early.reconciled)
        self.assertEqual(self.early_invoice.amount_residual, 2.0)

    def test_smaller_amount_beyond_the_discount_stays_open(self):
        self.mode.boleto_discount_account_id = self.discount_account
        payment = self._pay(self.early, 95.0, date(2026, 1, 10))
        self.assertFalse(self._write_off(payment, self.discount_account))
        self.assertEqual(self.early_invoice.amount_residual, 5.0)

    def test_smaller_amount_without_discount_in_the_term_stays_open(self):
        self.mode.boleto_discount_account_id = self.discount_account
        payment = self._pay(self.first, 95.0, date(2026, 1, 10))
        self.assertFalse(self._write_off(payment, self.discount_account))
        self.assertEqual(self.invoice.amount_residual, 105.0)
