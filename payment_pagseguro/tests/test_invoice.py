# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date, datetime, timedelta
from unittest.mock import MagicMock, patch

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.account.tests.common import AccountTestInvoicingCommon

from .common import (
    BARCODE,
    DOWNLOAD,
    PDF_URL,
    QR_TEXT,
    FakeResponse,
    charge,
    fake_api,
    order,
)

LOGGERS = (
    "odoo.addons.payment_pagseguro.models.payment_provider",
    "odoo.addons.payment_pagseguro.models.payment_transaction",
    "odoo.addons.payment_pagseguro.models.account_move",
)


def boleto_answer(reference, index):
    return order(
        reference,
        charge(
            reference,
            status="WAITING",
            method="BOLETO",
            id=f"CHAR_{index}",
            payment_method={
                "boleto": {
                    "id": f"BOL-{index}",
                    "barcode": BARCODE,
                    "due_date": "2026-12-10",
                }
            },
            links=[{"rel": "SELF", "href": PDF_URL, "media": "application/pdf"}],
        ),
    )


@tagged("post_install", "-at_install")
class TestPagseguroInvoice(AccountTestInvoicingCommon):
    chart_template = "generic_coa"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # In a Brazilian database the company uses LATAM documents, which the
        # invoices of these tests do not have.
        journal = cls.company_data["default_journal_sale"]
        if "l10n_latam_use_documents" in journal._fields:
            journal.l10n_latam_use_documents = False
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.provider = cls.env.ref(
            "payment_pagseguro.payment_provider_pagseguro"
        ).sudo()
        cls.provider.write(
            {
                "pagseguro_token": "TOKEN",
                "pagseguro_public_key": "KEY",
                "company_id": cls.env.company.id,
                "state": "test",
            }
        )
        journal = cls.company_data["default_journal_bank"]
        cls.payment_mode = cls.env["account.payment.mode"].create(
            {
                "name": "PagBank",
                "bank_account_link": "fixed",
                "fixed_journal_id": journal.id,
                "payment_method_id": cls.env.ref(
                    "account.account_payment_method_manual_in"
                ).id,
                "generate_boletos_on_invoice": True,
                "payment_provider_id": cls.provider.id,
                "payment_boleto_instructions": "No payment after 30 days",
            }
        )
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Maria Souza",
                "email": "maria@example.com",
                "vat": "123.456.789-09",
                "street_name": "Rua das Flores",
                "street_number": "100",
                "district": "Centro",
                "city": "Sao Paulo",
                "zip": "01001-000",
                "state_id": cls.env.ref("base.state_br_sp").id,
                "country_id": cls.env.ref("base.br").id,
            }
        )
        cls.term = cls.env["account.payment.term"].create(
            {
                "name": "30/60",
                "line_ids": [
                    (0, 0, {"value": "percent", "value_amount": 50.0, "nb_days": 30}),
                    (0, 0, {"value": "percent", "value_amount": 50.0, "nb_days": 60}),
                ],
            }
        )
        # PagBank dates are in Brazil, as in the module.
        cls.today = fields.Date.context_today(
            cls.env.user.with_context(tz="America/Sao_Paulo")
        )

    def _invoice(self, post=True):
        invoice = self.init_invoice(
            "out_invoice",
            partner=self.partner,
            amounts=[1000.0],
            taxes=self.env["account.tax"],
            post=False,
        )
        invoice.write(
            {
                "invoice_payment_term_id": self.term.id,
                "payment_mode_id": self.payment_mode.id,
            }
        )
        if post:
            invoice.action_post()
        return invoice

    def test_one_boleto_per_installment_on_posting(self):
        invoice = self._invoice(post=False)
        txs_before = self.env["payment.transaction"].sudo().search_count([])
        reference_answers = []

        def answer(method, url, json=None, headers=None, timeout=None):
            reference = json["reference_id"]
            reference_answers.append(reference)
            index = len(reference_answers)
            return FakeResponse(boleto_answer(reference, index))

        with (
            patch(
                "odoo.addons.payment_pagseguro.models.payment_provider.requests.request",
                side_effect=answer,
            ) as request,
            patch(DOWNLOAD, return_value=MagicMock(content=b"%PDF-1")),
        ):
            invoice.action_post()
            # Posting again must not issue a second boleto.
            invoice.generate_boletos()
        self.assertEqual(request.call_count, 2)
        txs = invoice.sudo().transaction_ids
        self.assertEqual(len(txs), 2)
        self.assertEqual(
            self.env["payment.transaction"].sudo().search_count([]), txs_before + 2
        )
        self.assertEqual(txs.move_line_id, invoice.due_line_ids)
        self.assertEqual(set(txs.mapped("state")), {"pending"})
        self.assertEqual(set(txs.mapped("payment_method_id.code")), {"boleto"})
        self.assertEqual(set(txs.mapped("amount")), {500.0})
        self.assertTrue(all(txs.mapped("is_boleto_payment")))
        self.assertTrue(all(txs.mapped("digitable_line")))
        self.assertEqual(sorted(txs.mapped("provider_reference")), ["CHAR_1", "CHAR_2"])
        first_call = request.call_args_list[0].kwargs["json"]
        boleto = first_call["charges"][0]["payment_method"]["boleto"]
        self.assertEqual(
            boleto["instruction_lines"]["line_1"], "No payment after 30 days"
        )
        due_dates = sorted(invoice.due_line_ids.mapped("date_maturity"))
        self.assertEqual(boleto["due_date"], str(max(due_dates[0], self.today)))
        self.assertEqual(first_call["charges"][0]["amount"]["value"], 50000)
        self.assertEqual(invoice._boleto_report_transactions(), txs.sorted("due_date"))

    def test_canceled_installment_gets_a_new_charge(self):
        invoice = self._invoice(post=False)
        with (
            patch(
                "odoo.addons.payment_pagseguro.models.payment_provider.requests.request",
                side_effect=lambda method, url, json=None, **kw: FakeResponse(
                    boleto_answer(json["reference_id"], 1)
                ),
            ) as request,
            patch(DOWNLOAD, return_value=MagicMock(content=b"%PDF-1")),
        ):
            invoice.action_post()
            first = invoice.sudo().transaction_ids.sorted("due_date")[0]
            first._set_canceled()
            invoice.generate_boletos()
        self.assertEqual(request.call_count, 3)
        self.assertEqual(len(invoice.sudo().transaction_ids), 3)

    def test_pix_per_installment(self):
        self.provider.pagseguro_installment_method = "pix"
        invoice = self._invoice(post=False)

        def answer(method, url, json=None, headers=None, timeout=None):
            reference = json["reference_id"]
            return FakeResponse(
                order(
                    reference,
                    charge(
                        reference,
                        status="WAITING",
                        method="PIX",
                        payment_method={
                            "pix": json["charges"][0]["payment_method"]["pix"]
                        },
                        qr_code={"id": "QRCO_1", "text": QR_TEXT},
                    ),
                )
            )

        with patch(
            "odoo.addons.payment_pagseguro.models.payment_provider.requests.request",
            side_effect=answer,
        ) as request:
            invoice.action_post()
        txs = invoice.sudo().transaction_ids
        self.assertEqual(set(txs.mapped("payment_method_id.code")), {"pix"})
        self.assertEqual(set(txs.mapped("pix_copia_cola")), {QR_TEXT})
        for call in request.call_args_list:
            self.assertEqual(
                call.kwargs["json"]["charges"][0]["payment_method"]["type"], "PIX"
            )

    def test_pix_of_an_installment_lasts_until_the_end_of_its_due_day(self):
        self.provider.pagseguro_installment_method = "pix"
        invoice = self._invoice(post=False)
        installment = invoice.due_line_ids.sorted("date_maturity")[0]
        tx = (
            self.env["payment.transaction"]
            .sudo()
            .create(invoice._pagseguro_prepare_transaction_values(installment, 1))
        )
        due = date.today() + timedelta(days=10)
        tx.due_date = due
        expiration = tx._pagseguro_pix_expiration()
        # 23:59:59 in Sao Paulo (UTC-3): 02:59:59 UTC of the next day.
        self.assertEqual(expiration.date(), due + timedelta(days=1))
        self.assertEqual(expiration.hour, 2)
        # A due date already gone still gives the payer one hour.
        tx.due_date = date(2020, 1, 1)
        late = tx._pagseguro_pix_expiration()
        gap = late - datetime.utcnow() - timedelta(hours=1)
        self.assertLess(abs(gap), timedelta(minutes=5))

    @mute_logger(*LOGGERS)
    def test_failure_takes_back_the_charges_already_issued(self):
        invoice = self._invoice(post=False)
        calls = []

        def answer(method, url, json=None, headers=None, timeout=None):
            calls.append((method, url.split(".com/", 1)[-1]))
            if len(calls) == 1:
                return FakeResponse(boleto_answer(json["reference_id"], 1))
            if len(calls) == 2:
                return FakeResponse({"error_messages": [{"code": "1"}]}, status=400)
            return FakeResponse(charge("x", status="CANCELED"))

        with (
            patch(
                "odoo.addons.payment_pagseguro.models.payment_provider.requests.request",
                side_effect=answer,
            ),
            patch(DOWNLOAD, return_value=MagicMock(content=b"%PDF-1")),
        ):
            with self.assertRaises(ValidationError):
                invoice.action_post()
        self.assertEqual(
            calls,
            [
                ("POST", "orders"),
                ("POST", "orders"),
                ("POST", "charges/CHAR_1/cancel"),
            ],
        )
        self.assertEqual(invoice.state, "draft")

    @mute_logger(*LOGGERS)
    def test_cancel_failure_does_not_hide_the_original_error(self):
        invoice = self._invoice(post=False)
        calls = []

        def answer(method, url, json=None, headers=None, timeout=None):
            calls.append(url)
            if len(calls) == 1:
                return FakeResponse(boleto_answer(json["reference_id"], 1))
            return FakeResponse({"error_messages": [{"code": "1"}]}, status=400)

        with (
            patch(
                "odoo.addons.payment_pagseguro.models.payment_provider.requests.request",
                side_effect=answer,
            ),
            patch(DOWNLOAD, return_value=MagicMock(content=b"%PDF-1")),
        ):
            with self.assertRaisesRegex(ValidationError, "communication"):
                invoice.action_post()
        self.assertEqual(len(calls), 3)

    def test_disabled_provider(self):
        invoice = self._invoice(post=False)
        self.provider.state = "disabled"
        with self.assertRaisesRegex(UserError, "disabled"):
            invoice.action_post()

    def test_other_providers_are_left_alone(self):
        other = (
            self.env["payment.provider"]
            .sudo()
            .create({"name": "Other", "code": "none", "state": "test"})
        )
        self.payment_mode.payment_provider_id = other
        invoice = self._invoice(post=False)
        with fake_api() as api:
            invoice.action_post()
        self.assertFalse(api.calls)
        self.assertFalse(invoice.sudo().transaction_ids)
