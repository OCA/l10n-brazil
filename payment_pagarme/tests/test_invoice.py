# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date, timedelta
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from .common import (
    FETCH_PDF,
    REQUEST,
    MuteExpectedLogs,
    boleto_charge,
    pix_charge,
)


def _answers(kind="boleto"):
    """One order per call, each with its own id."""
    counter = {"n": 0}

    def make_request(self, endpoint, payload=None, method="POST"):
        counter["n"] += 1
        n = counter["n"]
        cents = payload["items"][0]["amount"]
        build = boleto_charge if kind == "boleto" else pix_charge
        charge = build(cents)
        charge["id"] = f"ch_{n}"
        return {"id": f"or_{n}", "status": "pending", "charges": [charge]}

    return make_request


@tagged("post_install", "-at_install")
class TestInvoiceCharges(MuteExpectedLogs, AccountTestInvoicingCommon):
    chart_template = "generic_coa"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # In a Brazilian database the company uses LATAM documents, which the
        # invoices of these tests do not have.
        journal = cls.company_data["default_journal_sale"]
        if "l10n_latam_use_documents" in journal._fields:
            journal.l10n_latam_use_documents = False
        cls.provider = cls.env["payment.provider"].create(
            {
                "name": "Pagar.me test",
                "code": "pagarme",
                "state": "test",
                "pagarme_public_key": "pk_test",
                "pagarme_secret_key": "sk_test",
                "company_id": cls.env.company.id,
            }
        )
        journal = cls.company_data["default_journal_bank"]
        cls.payment_mode = cls.env["account.payment.mode"].create(
            {
                "name": "Pagar.me",
                "bank_account_link": "fixed",
                "fixed_journal_id": journal.id,
                "payment_method_id": cls.env.ref(
                    "account.account_payment_method_manual_in"
                ).id,
                "generate_boletos_on_invoice": True,
                "payment_provider_id": cls.provider.id,
                "payment_boleto_instructions": "Pay until the due date",
                "payment_boleto_penalty": 2.0,
                "payment_boleto_interest": 1.0,
            }
        )
        cls.term = cls.env["account.payment.term"].create(
            {
                "name": "30/60",
                "line_ids": [
                    (0, 0, {"value": "percent", "value_amount": 40.0, "nb_days": 30}),
                    (0, 0, {"value": "percent", "value_amount": 60.0, "nb_days": 60}),
                ],
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {"name": "Cliente", "email": "cliente@example.com"}
        )

    def _invoice(self, post=True):
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "invoice_date": date.today() - timedelta(days=1),
                "invoice_payment_term_id": self.term.id,
                "payment_mode_id": self.payment_mode.id,
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "name": "Service",
                            "quantity": 1,
                            "price_unit": 1000.0,
                            "tax_ids": [(6, 0, [])],
                        },
                    )
                ],
            }
        )
        if post:
            invoice.action_post()
        return invoice

    def _txs(self, invoice):
        return invoice.transaction_ids.filtered(
            lambda t: t.provider_code == "pagarme"
        ).sorted(lambda t: (t.due_date, t.id))

    def test_one_boleto_per_installment(self):
        with patch(REQUEST, _answers()), patch(FETCH_PDF, return_value=None):
            invoice = self._invoice()
        txs = self._txs(invoice)
        self.assertEqual(len(txs), 2)
        self.assertEqual(txs.move_line_id, invoice.due_line_ids)
        self.assertEqual(txs.mapped("amount"), [400.0, 600.0])
        self.assertEqual(set(txs.mapped("state")), {"pending"})
        self.assertTrue(all(txs.mapped("digitable_line")))
        self.assertEqual(set(txs.mapped("payment_method_id.code")), {"boleto"})
        self.assertEqual(len(set(txs.mapped("pagarme_order_id"))), 2)
        self.assertEqual(txs[0].due_date, date(2026, 12, 20))

    def test_boleto_sent_with_the_payment_mode_charges(self):
        sent = []

        answer = _answers()

        def make_request(provider, endpoint, payload=None, method="POST"):
            sent.append(payload)
            return answer(provider, endpoint, payload, method)

        with patch(REQUEST, make_request), patch(FETCH_PDF, return_value=None):
            self._invoice()
        boleto = sent[0]["payments"][0]["boleto"]
        self.assertEqual(boleto["instructions"], "Pay until the due date")
        self.assertEqual(boleto["fine"]["amount"], 2.0)
        self.assertEqual(boleto["interest"]["amount"], 1.0)
        self.assertEqual(sent[0]["items"][0]["amount"], 40000)

    def test_generate_again_is_idempotent(self):
        with patch(REQUEST, _answers()), patch(FETCH_PDF, return_value=None):
            invoice = self._invoice()
            invoice.generate_boletos()
        self.assertEqual(len(self._txs(invoice)), 2)

    def test_canceled_installment_gets_a_new_charge(self):
        with patch(REQUEST, _answers()), patch(FETCH_PDF, return_value=None):
            invoice = self._invoice()
            first = self._txs(invoice)[0]
            first._set_canceled()
            invoice.generate_boletos()
        self.assertEqual(len(self._txs(invoice)), 3)

    def test_pix_per_installment(self):
        self.provider.pagarme_invoice_charge = "pix"
        with patch(REQUEST, _answers("pix")):
            invoice = self._invoice()
        txs = self._txs(invoice)
        self.assertEqual(set(txs.mapped("payment_method_id.code")), {"pix"})
        self.assertTrue(all(txs.mapped("pix_copia_cola")))
        self.assertEqual(set(txs.mapped("state")), {"pending"})

    def test_pix_of_an_installment_lasts_until_its_due_day(self):
        self.provider.pagarme_invoice_charge = "pix"
        sent = []
        answer = _answers("pix")

        def make_request(provider, endpoint, payload=None, method="POST"):
            sent.append(payload["payments"][0]["pix"]["expires_in"])
            return answer(provider, endpoint, payload, method)

        with patch(REQUEST, make_request):
            invoice = self._invoice()
        first, second = self._txs(invoice)
        self.assertGreater(sent[0], 28 * 86400)
        self.assertLess(sent[0], 31 * 86400)
        self.assertGreater(sent[1], sent[0])
        # Two days back: the due day is over in Brazil whatever the hour in UTC.
        first.due_date = date.today() - timedelta(days=2)
        self.assertEqual(first._pagarme_get_pix_expires_in(), 3600)

    def test_second_installment_paid_first(self):
        with patch(REQUEST, _answers()), patch(FETCH_PDF, return_value=None):
            invoice = self._invoice()
        first, second = self._txs(invoice)
        paid = boleto_charge(60000, status="paid")
        answer = {"id": second.pagarme_order_id, "status": "paid", "charges": [paid]}
        with patch(REQUEST, return_value=answer), patch(FETCH_PDF, return_value=None):
            second._pagarme_refresh()
        self.assertEqual(second.state, "done")
        self.assertEqual(first.state, "pending")
        line = self.env.ref("account.account_payment_method_manual_in")
        journal = self.company_data["default_journal_bank"]
        method_line = (
            journal.inbound_payment_method_line_ids.filtered(
                lambda m: m.payment_method_id == line
            )[:1]
            or journal.inbound_payment_method_line_ids[:1]
        )
        second._create_payment(payment_method_line_id=method_line.id)
        self.assertTrue(second.move_line_id.reconciled)
        self.assertFalse(first.move_line_id.reconciled)

    def test_disabled_provider(self):
        self.provider.state = "disabled"
        invoice = self._invoice(post=False)
        with self.assertRaisesRegex(UserError, "disabled"):
            invoice.action_post()

    def test_other_providers_are_ignored(self):
        other = self.env["payment.provider"].create(
            {"name": "Other", "code": "none", "state": "test"}
        )
        self.payment_mode.payment_provider_id = other
        with patch(REQUEST) as request:
            invoice = self._invoice()
        request.assert_not_called()
        self.assertFalse(self._txs(invoice))
