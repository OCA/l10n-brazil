# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date, timedelta

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from .. import const
from ..utils import GetnetApiError
from .common import (
    FakeGatewayMixin,
    boleto_response,
    create_brazilian_partner,
    pix_response,
    prepare_getnet_provider,
)


@tagged("post_install", "-at_install")
class TestGetnetInvoice(FakeGatewayMixin, AccountTestInvoicingCommon):
    chart_template = "generic_coa"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # In a Brazilian database the company uses LATAM documents, which the
        # invoices of these tests do not have.
        journal = cls.company_data["default_journal_sale"]
        if "l10n_latam_use_documents" in journal._fields:
            journal.l10n_latam_use_documents = False
        cls.provider = prepare_getnet_provider(cls.env, company_id=cls.env.company.id)
        cls.partner = create_brazilian_partner(
            cls.env,
            name="Cliente Boleto",
            is_company=True,
            vat="98.016.373/0001-55",
            email="financeiro@example.com",
        )
        cls.payment_mode = cls.env["account.payment.mode"].create(
            {
                "name": "Getnet",
                "bank_account_link": "fixed",
                "fixed_journal_id": cls.company_data["default_journal_bank"].id,
                "payment_method_id": cls.env.ref(
                    "account.account_payment_method_manual_in"
                ).id,
                "generate_boletos_on_invoice": True,
                "payment_provider_id": cls.provider.id,
                "payment_boleto_penalty": 0.02,
                "payment_boleto_interest": 0.01,
                "payment_boleto_instructions": "Nao receber apos o vencimento",
            }
        )
        cls.payment_term = cls.env["account.payment.term"].create(
            {
                "name": "30/60/90",
                "line_ids": [
                    Command.create(
                        {"value": "percent", "value_amount": 30.0, "nb_days": 30}
                    ),
                    Command.create(
                        {"value": "percent", "value_amount": 30.0, "nb_days": 60}
                    ),
                    Command.create(
                        {"value": "percent", "value_amount": 40.0, "nb_days": 90}
                    ),
                ],
            }
        )

    def setUp(self):
        super().setUp()
        self._start_fake_gateway()
        self.responses[const.BOLETO_PATH] = boleto_response()

    def _invoice(self, post=True):
        invoice = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.partner.id,
                "invoice_date": date.today() - timedelta(days=5),
                "invoice_payment_term_id": self.payment_term.id,
                "payment_mode_id": self.payment_mode.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "name": "Servico",
                            "quantity": 1,
                            "price_unit": 1000.0,
                            "tax_ids": [Command.set([])],
                        }
                    )
                ],
            }
        )
        if post:
            invoice.action_post()
        return invoice

    def _getnet_txs(self, invoice):
        return invoice.transaction_ids.filtered(
            lambda t: t.provider_code == "getnet"
        ).sorted(lambda t: (t.due_date, t.id))

    def test_a_boleto_for_each_installment(self):
        invoice = self._invoice()
        txs = self._getnet_txs(invoice)
        self.assertEqual(len(txs), 3)
        self.assertEqual(
            [call["payload"]["amount"] for call in self._calls_to(const.BOLETO_PATH)],
            [30000, 30000, 40000],
        )
        for tx, line in zip(
            txs, invoice.due_line_ids.sorted("date_maturity"), strict=True
        ):
            self.assertEqual(tx.state, "pending")
            self.assertEqual(tx.move_line_id, line)
            self.assertTrue(tx.due_date)
            self.assertTrue(tx.is_boleto_payment)
            self.assertTrue(tx.digitable_line)
        first = self._calls_to(const.BOLETO_PATH)[0]["payload"]["boleto"]
        self.assertEqual(first["instructions"], "Nao receber apos o vencimento")
        due = txs[0].move_line_id.date_maturity
        self.assertEqual(first["expiration_date"], due.strftime("%d/%m/%Y"))

    def test_boletos_are_issued_once(self):
        invoice = self._invoice()
        calls = len(self.calls)
        invoice.generate_boletos()
        self.assertEqual(len(self.calls), calls)
        self.assertEqual(len(self._getnet_txs(invoice)), 3)

    def test_pix_for_each_installment(self):
        self.provider.getnet_invoice_charge = "pix"
        self.responses[const.PIX_PATH] = pix_response()
        invoice = self._invoice()
        txs = self._getnet_txs(invoice)
        self.assertEqual(len(txs), 3)
        for tx in txs:
            self.assertEqual(tx.payment_method_id.code, "pix")
            self.assertTrue(tx.pix_copia_cola)
            self.assertEqual(tx.state, "pending")
        seconds = int(
            self._calls_to(const.PIX_PATH)[0]["headers"]["x-qrcode-expiration-time"]
        )
        self.assertGreater(seconds, 20 * 86400)
        self.provider.getnet_invoice_charge = "boleto"

    def test_installment_paid_at_getnet(self):
        invoice = self._invoice()
        tx = self._getnet_txs(invoice)[0]
        tx._handle_notification_data(
            "getnet",
            {
                "reference": tx.reference,
                "payment_type": "boleto",
                "payment_id": tx.provider_reference,
                "status": "PAID",
            },
        )
        self.assertEqual(tx.state, "done")

    def test_gateway_error_stops_the_posting(self):
        self.responses[const.BOLETO_PATH] = GetnetApiError("Sem conexao")
        with self.assertRaises(UserError):
            self._invoice()

    def test_disabled_provider(self):
        self.provider.state = "disabled"
        with self.assertRaises(UserError):
            self._invoice()
        self.provider.state = "test"

    def test_provider_without_the_payment_method(self):
        boleto = self.env.ref("payment.payment_method_boleto")
        self.provider.payment_method_ids = [Command.unlink(boleto.id)]
        with self.assertRaises(UserError):
            self._invoice()
        self.provider.payment_method_ids = [Command.link(boleto.id)]

    def test_other_providers_are_left_alone(self):
        other = self.env["account.payment.mode"].create(
            {
                "name": "Other",
                "bank_account_link": "fixed",
                "fixed_journal_id": self.company_data["default_journal_bank"].id,
                "payment_method_id": self.env.ref(
                    "account.account_payment_method_manual_in"
                ).id,
                "generate_boletos_on_invoice": False,
            }
        )
        invoice = self._invoice(post=False)
        invoice.payment_mode_id = other
        invoice.action_post()
        self.assertFalse(self.calls)
