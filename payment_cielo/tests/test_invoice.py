# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account_payment.tests.common import AccountPaymentCommon

from .common import (
    PAYMENT_ID,
    REQUEST,
    boleto_response,
    pix_response,
)


@tagged("post_install", "-at_install")
class TestInvoiceCharges(AccountPaymentCommon):
    chart_template = "generic_coa"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # In a Brazilian database the company uses LATAM documents, which the
        # invoices of these tests do not have.
        journal = cls.company_data["default_journal_sale"]
        if "l10n_latam_use_documents" in journal._fields:
            journal.l10n_latam_use_documents = False
        cls.cielo = cls._prepare_provider(
            "cielo",
            update_values={
                "cielo_merchant_id": "8937bd5b-9796-494d-9fe5-f76b3e4da633",
                "cielo_merchant_key": "XKGHUBSBKIRXKAVPSKWLVXYCLVJUGTNZLIHPUSYV",
                "available_currency_ids": [
                    Command.set(cls.env.company.currency_id.ids)
                ],
            },
        )
        cls.env.ref("payment.payment_method_boleto").active = True
        cls.env.ref("payment.payment_method_pix").active = True
        journal = cls.company_data["default_journal_bank"]
        cls.payment_mode = cls.env["account.payment.mode"].create(
            {
                "name": "Cielo",
                "bank_account_link": "fixed",
                "fixed_journal_id": journal.id,
                "payment_method_id": cls.env.ref(
                    "account.account_payment_method_manual_in"
                ).id,
                "generate_boletos_on_invoice": True,
                "payment_provider_id": cls.cielo.id,
                "payment_boleto_instructions": "Pay until the due date",
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Cliente Boleto",
                "email": "financeiro@example.com",
                "vat": "98.016.373/0001-55",
                "street_name": "Rua dos Testes",
                "street_number": "100",
                "district": "Centro",
                "zip": "30140-071",
                "city": "Belo Horizonte",
                "state_id": cls.env.ref("base.state_br_mg").id,
                "country_id": cls.env.ref("base.br").id,
            }
        )
        cls.term = cls.env["account.payment.term"].create(
            {
                "name": "30/60",
                "line_ids": [
                    Command.create(
                        {"value": "percent", "value_amount": 50.0, "nb_days": 30}
                    ),
                    Command.create(
                        {"value": "percent", "value_amount": 50.0, "nb_days": 60}
                    ),
                ],
            }
        )

    def _invoice(self):
        return self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "invoice_date": fields.Date.today(),
                "invoice_payment_term_id": self.term.id,
                "payment_mode_id": self.payment_mode.id,
                "invoice_line_ids": [
                    Command.create(
                        {"name": "Service", "quantity": 1, "price_unit": 1000.0}
                    )
                ],
            }
        )

    def _cielo_txs(self, invoice):
        return invoice.transaction_ids.filtered(lambda t: t.provider_code == "cielo")

    def test_one_boleto_per_installment(self):
        invoice = self._invoice()
        with patch(REQUEST, return_value=boleto_response()) as request:
            invoice.action_post()
        txs = self._cielo_txs(invoice)
        self.assertEqual(len(txs), 2)
        self.assertEqual(request.call_count, 2)
        self.assertEqual(txs.move_line_id, invoice.due_line_ids)
        self.assertEqual(sorted(txs.mapped("amount")), [500.0, 500.0])
        self.assertEqual(set(txs.mapped("state")), {"pending"})
        self.assertEqual(set(txs.mapped("payment_method_id.code")), {"boleto"})
        payments = [call.args[1]["Payment"] for call in request.call_args_list]
        self.assertEqual({p["Type"] for p in payments}, {"Boleto"})
        self.assertEqual(
            sorted(p["ExpirationDate"] for p in payments),
            sorted(str(d) for d in invoice.due_line_ids.mapped("date_maturity")),
        )
        self.assertEqual(
            {p["Instructions"] for p in payments}, {"Pay until the due date"}
        )

    def test_posting_again_is_idempotent(self):
        invoice = self._invoice()
        with patch(REQUEST, return_value=boleto_response()):
            invoice.action_post()
        with patch(REQUEST) as request:
            invoice.generate_boletos()
        request.assert_not_called()
        self.assertEqual(len(self._cielo_txs(invoice)), 2)

    def test_pix_per_installment(self):
        self.cielo.cielo_invoice_charge = "pix"
        invoice = self._invoice()
        with patch(REQUEST, return_value=pix_response()) as request:
            invoice.action_post()
        txs = self._cielo_txs(invoice)
        self.assertEqual(len(txs), 2)
        self.assertTrue(all(txs.mapped("pix_copia_cola")))
        self.assertEqual(request.call_args.args[1]["Payment"]["Type"], "Pix")
        self.assertEqual(set(txs.mapped("payment_method_id.code")), {"pix"})
        self.assertEqual(txs[0].provider_reference, PAYMENT_ID)

    def test_disabled_provider(self):
        self.cielo.state = "disabled"
        invoice = self._invoice()
        with self.assertRaises(UserError):
            invoice.action_post()

    def test_other_providers_are_left_alone(self):
        self.payment_mode.payment_provider_id = self.dummy_provider
        invoice = self._invoice()
        with patch(REQUEST) as request:
            invoice.action_post()
        request.assert_not_called()
