# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
from datetime import date, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .. import const
from ..utils import GetnetApiError
from .common import (
    ACCESS_TOKEN,
    CARD,
    GetnetCommon,
    boleto_response,
    credit_response,
    denied_payload,
    fake_http_response,
)

CHALLENGE = "/v1/payments/credit/3ds/abc"


@tagged("post_install", "-at_install")
class TestGetnetCredit(GetnetCommon):
    def _pay(self, card=None, authentication=None, **values):
        card = CARD if card is None else card
        tx = self._create_transaction("direct", **values)
        tx._getnet_process_payment(card=card, authentication=authentication)
        return tx

    def _credit_payload(self):
        return self._calls_to(const.CREDIT_PATH)[0]["payload"]

    def test_full_payment_is_authorized_with_the_number_token(self):
        tx = self._pay()
        self.assertEqual(
            [call["endpoint"] for call in self.calls],
            [const.TOKEN_PATH, const.CREDIT_PATH],
        )
        token_payload = self._calls_to(const.TOKEN_PATH)[0]["payload"]
        self.assertEqual(token_payload["card_number"], "4012001037141112")
        self.assertEqual(token_payload["customer_id"], str(self.partner.id))
        payload = self._credit_payload()
        self.assertNotIn("4012001037141112", json.dumps(payload))
        self.assertEqual(payload["seller_id"], "seller-1")
        self.assertEqual(payload["amount"], 100000)
        self.assertEqual(payload["currency"], "BRL")
        self.assertEqual(payload["order"]["order_id"], tx.reference)
        credit = payload["credit"]
        self.assertEqual(credit["transaction_type"], "FULL")
        self.assertEqual(credit["number_installments"], 1)
        self.assertFalse(credit["delayed"])
        self.assertFalse(credit["authenticated"])
        self.assertNotIn("authentication", credit)
        card = credit["card"]
        self.assertEqual(card["number_token"], "tok-123")
        self.assertEqual(card["expiration_month"], "07")
        self.assertEqual(card["expiration_year"], "30")
        self.assertEqual(card["security_code"], "987")
        self.assertEqual(card["cardholder_name"], "JOAO DA SILVA")
        customer = payload["customer"]
        self.assertEqual(customer["document_type"], "CPF")
        self.assertEqual(customer["document_number"], "12345678909")
        self.assertEqual(customer["phone_number"], "5511987654321")
        self.assertEqual(customer["first_name"], "Maria")
        self.assertEqual(customer["last_name"], "Souza")
        self.assertEqual(customer["billing_address"]["country"], "Brasil")
        self.assertEqual(customer["billing_address"]["postal_code"], "01001000")
        self.assertEqual(tx.state, "done")

    def test_approval_is_recorded(self):
        brand = self.env["payment.method"].search(
            [("code", "=", "visa"), ("is_primary", "=", False)], limit=1
        )
        tx = self._pay()
        self.assertEqual(tx.provider_reference, "pay-1")
        self.assertEqual(tx.acquirer_reference, "019336")
        self.assertEqual(tx.authorization_code, "3263975321993160")
        self.assertEqual(tx.card_brand_id, brand)
        self.assertEqual(tx.installments, 1)
        self.assertEqual(tx.amount_charged, 1000.0)

    def test_soft_descriptor_is_sent(self):
        self.getnet.getnet_soft_descriptor = "KMEE LOJA"
        self._pay()
        self.assertEqual(
            self._credit_payload()["credit"]["soft_descriptor"], "KMEE LOJA"
        )

    def test_interest_of_the_issuer(self):
        self.responses[const.CREDIT_PATH] = credit_response(amount=106000)
        tx = self._pay(
            installments=6,
            installment_interest_amount=60.0,
            installment_interest_bearer="customer",
        )
        credit = self._credit_payload()["credit"]
        self.assertEqual(credit["transaction_type"], "INSTALL_WITH_INTEREST")
        self.assertEqual(credit["number_installments"], 6)
        self.assertEqual(self._credit_payload()["amount"], 106000)
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.installments, 6)
        self.assertEqual(tx.installment_interest_charged_by, "provider")
        self.assertEqual(tx.amount_charged, 1060.0)

    def test_interest_of_the_company(self):
        tx = self._pay(
            installments=6,
            installment_interest_amount=60.0,
            installment_interest_bearer="company",
        )
        credit = self._credit_payload()["credit"]
        self.assertEqual(credit["transaction_type"], "INSTALL_NO_INTEREST")
        self.assertEqual(credit["number_installments"], 6)
        self.assertEqual(self._credit_payload()["amount"], 100000)
        self.assertFalse(tx.installment_interest_charged_by)

    def test_interest_charged_by_the_merchant(self):
        tx = self._pay(
            installments=3,
            installment_interest_amount=60.0,
            installment_interest_bearer="customer",
            installment_interest_charged_by="merchant",
        )
        credit = self._credit_payload()["credit"]
        self.assertEqual(credit["transaction_type"], "INSTALL_NO_INTEREST")
        self.assertEqual(self._credit_payload()["amount"], 100000)
        self.assertEqual(tx.installment_interest_charged_by, "merchant")

    def test_installments_without_interest(self):
        self._pay(installments=3)
        credit = self._credit_payload()["credit"]
        self.assertEqual(credit["transaction_type"], "INSTALL_NO_INTEREST")
        self.assertEqual(credit["number_installments"], 3)

    def test_amount_the_gateway_charged_is_recorded(self):
        self.responses[const.CREDIT_PATH] = credit_response(amount=100500)
        tx = self._pay()
        self.assertEqual(tx.amount_charged, 1005.0)

    def test_unknown_brand_leaves_the_brand_empty(self):
        response = credit_response()
        response["credit"]["brand"] = "Unknown Card"
        self.responses[const.CREDIT_PATH] = response
        self.assertFalse(self._pay().card_brand_id)
        self.assertEqual(
            self._create_transaction("direct", reference="T2")
            ._getnet_find_brand("American Express")
            .code,
            "amex",
        )

    def test_denied_payment(self):
        self.responses[const.CREDIT_PATH] = GetnetApiError(
            "CARTAO EXCEDEU O LIMITE", status_code=402, payload=denied_payload()
        )
        tx = self._pay(installments=12)
        self.assertEqual(tx.state, "error")
        self.assertIn("CARTAO EXCEDEU", tx.state_message)
        self.assertEqual(tx.provider_reference, "pay-denied")
        self.assertEqual(tx.acquirer_reference, "019258")
        self.assertEqual(tx.authorization_code, "2843793321993161")

    def test_error_of_the_tokenization(self):
        self.responses[const.TOKEN_PATH] = GetnetApiError("Cartao invalido")
        tx = self._pay()
        self.assertEqual(tx.state, "error")
        self.assertEqual(tx.state_message, "Cartao invalido")
        self.assertFalse(self._calls_to(const.CREDIT_PATH))

    def test_incomplete_card(self):
        tx = self._pay(card={"number": "4012001037141112"})
        self.assertEqual(tx.state, "error")
        self.assertFalse(self.calls)
        tx = self._create_transaction("direct", reference="T2")
        tx._getnet_process_payment()
        self.assertEqual(tx.state, "error")

    def test_payment_is_issued_once(self):
        tx = self._pay()
        calls = len(self.calls)
        self.assertFalse(tx._getnet_process_payment(card=CARD))
        self.assertEqual(len(self.calls), calls)

    def test_manual_capture_and_void(self):
        self.getnet.capture_manually = True
        self.responses[const.CREDIT_PATH] = credit_response(status="AUTHORIZED")
        tx = self._pay()
        self.assertTrue(self._credit_payload()["credit"]["delayed"])
        self.assertEqual(tx.state, "authorized")
        confirm = const.CREDIT_CONFIRM_PATH.format("pay-1")
        self.responses[confirm] = credit_response(status="CONFIRMED")
        tx._send_capture_request()
        self.assertEqual(tx.state, "done")
        self.assertEqual(self._calls_to(confirm)[0]["method"], "POST")

        void_tx = self._create_transaction(
            "direct", reference="T-void", provider_reference="pay-2"
        )
        void_tx._set_authorized()
        cancel = const.CREDIT_CANCEL_PATH.format("pay-2")
        self.responses[cancel] = {"payment_id": "pay-2", "status": "CANCELED"}
        void_tx._send_void_request()
        self.assertEqual(void_tx.state, "cancel")

    def test_refund(self):
        tx = self._pay()
        cancel = const.CREDIT_CANCEL_PATH.format("pay-1")
        self.responses[cancel] = {
            "payment_id": "pay-1",
            "status": "CANCELED",
            "credit_cancel": {"message": "Credit transaction cancelled successfully"},
        }
        refund_tx = tx._send_refund_request()
        self.assertEqual(refund_tx.operation, "refund")
        self.assertEqual(refund_tx.state, "done")
        self.assertEqual(tx.state, "done")
        self.assertEqual(self._calls_to(cancel)[0]["payload"], None)

    def test_pix_cannot_be_refunded(self):
        tx = self._create_transaction(
            "direct",
            payment_method_id=self.pix_method.id,
            provider_reference="pix-1",
        )
        tx._set_done()
        with self.assertRaises(UserError):
            tx._send_refund_request()

    def test_sync_from_the_gateway(self):
        tx = self._pay()
        tx.write({"state": "pending"})
        self.responses["/v1/payments/pay-1"] = {"status": "APPROVED", "amount": 100000}
        tx._getnet_sync_from_gateway()
        self.assertEqual(tx.state, "done")

    @mute_logger("odoo.addons.payment_getnet.models.payment_transaction")
    def test_unknown_status_changes_nothing(self):
        tx = self._create_transaction("direct", provider_reference="pay-5")
        tx._set_pending()
        tx._handle_notification_data(
            "getnet",
            {"reference": tx.reference, "payment_id": "pay-5", "status": "WHAT"},
        )
        self.assertEqual(tx.state, "pending")

    def test_states_of_the_statuses(self):
        for status, state in (
            ("PAID", "done"),
            ("CANCELED", "cancel"),
            ("EXPIRED", "cancel"),
            ("DENIED", "error"),
            ("AUTHORIZED", "done"),
        ):
            tx = self._create_transaction(
                "direct", reference=f"T-{status}", provider_reference=f"id-{status}"
            )
            tx._handle_notification_data(
                "getnet",
                {
                    "reference": tx.reference,
                    "payment_id": tx.provider_reference,
                    "status": status,
                },
            )
            self.assertEqual(tx.state, state, status)
        # Repeating a notification changes nothing.
        denied = self._get_tx("T-DENIED")
        denied._handle_notification_data(
            "getnet", {"reference": denied.reference, "status": "DENIED"}
        )
        self.assertEqual(denied.state, "error")

    def test_notification_finds_the_transaction(self):
        tx = self._create_transaction("direct", provider_reference="pay-7")
        Transaction = self.env["payment.transaction"]
        found = Transaction._get_tx_from_notification_data(
            "getnet", {"reference": tx.reference}
        )
        self.assertEqual(found, tx)
        found = Transaction._get_tx_from_notification_data(
            "getnet", {"payment_id": "pay-7"}
        )
        self.assertEqual(found, tx)
        with self.assertRaises(ValidationError):
            Transaction._get_tx_from_notification_data(
                "getnet", {"reference": "nothing", "payment_id": "nothing"}
            )
        self.assertFalse(
            Transaction._get_tx_from_notification_data("none", {"reference": "x"})
        )

    def test_processing_values_are_sealed(self):
        tx = self._create_transaction("direct")
        with patch(ACCESS_TOKEN, side_effect=self._generate_test_access_token):
            values = tx._get_processing_values()
        self.assertEqual(values["converted_amount"], 100000)
        self.assertTrue(values["access_token"])
        dummy_tx = self._create_transaction(
            "direct",
            reference="T-dummy",
            provider_id=self.dummy_provider.id,
            payment_method_id=self.env.ref("payment.payment_method_unknown").id,
        )
        self.assertFalse(
            dummy_tx._get_specific_processing_values(
                {"reference": "x", "partner_id": 1}
            )
        )

    @mute_logger("odoo.addons.payment_getnet.models.payment_transaction")
    def test_cron_syncs_the_open_payments(self):
        pix = self._create_transaction(
            "direct",
            reference="T-pix",
            provider_reference="pix-9",
            payment_method_id=self.pix_method.id,
        )
        pix._set_pending()
        bad = self._create_transaction(
            "direct",
            reference="T-bad",
            provider_reference="pix-8",
            payment_method_id=self.pix_method.id,
        )
        bad._set_pending()
        self.responses["/v1/payments/pix-9"] = {"status": "PAID"}
        self.responses["/v1/payments/pix-8"] = GetnetApiError("down")
        self.env["payment.transaction"]._cron_getnet_sync_pending()
        self.assertEqual(pix.state, "done")
        self.assertEqual(bad.state, "pending")


@tagged("post_install", "-at_install")
class TestGetnetThreeDS(GetnetCommon):
    def _pay(self, authentication=None):
        tx = self._create_transaction("direct")
        challenge = tx._getnet_process_payment(card=CARD, authentication=authentication)
        return tx, challenge

    def test_payment_without_challenge(self):
        tx, challenge = self._pay()
        self.assertFalse(challenge)
        self.assertFalse(
            self._calls_to(const.CREDIT_PATH)[0]["payload"]["credit"]["authenticated"]
        )
        self.assertEqual(tx.state, "done")

    def test_authentication_is_sent(self):
        authentication = {
            "eci": "05",
            "ucaf": "AAABBB",
            "xid": "xid-1",
            "tdsver": "2",
            "tdsdsxid": "ds-1",
            "ignored": "x",
        }
        self._pay(authentication)
        credit = self._calls_to(const.CREDIT_PATH)[0]["payload"]["credit"]
        self.assertTrue(credit["authenticated"])
        self.assertEqual(
            credit["authentication"],
            {
                "eci": "05",
                "ucaf": "AAABBB",
                "xid": "xid-1",
                "tdsver": "2",
                "tdsdsxid": "ds-1",
            },
        )

    def test_failed_authentication_is_not_sent(self):
        self._pay({"eci": "07", "ucaf": "AAA"})
        credit = self._calls_to(const.CREDIT_PATH)[0]["payload"]["credit"]
        self.assertFalse(credit["authenticated"])
        self.assertNotIn("authentication", credit)

    def test_payment_with_challenge(self):
        self.responses[const.CREDIT_PATH] = credit_response(
            status="PENDING",
            additional_data={
                "_links": [{"rel": "3ds_html", "href": CHALLENGE, "type": "GET"}]
            },
        )
        tx, challenge = self._pay()
        self.assertEqual(challenge, CHALLENGE)
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.getnet_challenge_url, CHALLENGE)
        self.assertEqual(tx.provider_reference, "pay-1")
        # The payer authenticates: Getnet notifies the approval.
        self.responses["/v1/payments/pay-1"] = {"status": "APPROVED"}
        tx._getnet_sync_from_gateway()
        self.assertEqual(tx.state, "done")

    def test_link_of_the_challenge_is_found_where_getnet_puts_it(self):
        Transaction = self.env["payment.transaction"]
        self.assertFalse(Transaction._getnet_find_challenge_url({}))
        self.assertFalse(
            Transaction._getnet_find_challenge_url(
                {"_links": [{"rel": "self", "href": "/x"}]}
            )
        )
        self.assertEqual(
            Transaction._getnet_find_challenge_url(
                {"credit": {"_links": [{"rel": "3ds", "href": "/y"}]}}
            ),
            "/y",
        )


@tagged("post_install", "-at_install")
class TestGetnetPixAndBoleto(GetnetCommon):
    def test_pix_at_the_checkout(self):
        tx = self._create_transaction("direct", payment_method_id=self.pix_method.id)
        tx._getnet_process_payment()
        call = self._calls_to(const.PIX_PATH)[0]
        self.assertEqual(
            call["payload"],
            {
                "amount": 100000,
                "currency": "BRL",
                "order_id": tx.reference,
                "customer_id": str(self.partner.id),
            },
        )
        self.assertEqual(call["headers"], {"x-qrcode-expiration-time": "1800"})
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.provider_reference, "pix-1")
        self.assertTrue(tx.pix_copia_cola.startswith("00020101"))
        self.assertEqual(tx.txid, "05001000000052195901000171942")
        self.assertEqual(tx.due_date, date(2026, 11, 29))
        self.assertTrue(tx._l10n_br_shows_payment_instructions())

    def test_pix_validity_follows_the_due_date(self):
        tx = self._create_transaction(
            "direct",
            payment_method_id=self.pix_method.id,
            due_date=date.today() + timedelta(days=10),
        )
        self.assertGreater(tx._getnet_pix_expiration_seconds(), 9 * 86400)
        tx.due_date = date.today() - timedelta(days=1)
        self.assertEqual(tx._getnet_pix_expiration_seconds(), 60)

    def test_pix_refused(self):
        self.responses[const.PIX_PATH] = GetnetApiError("Pix fora do ar")
        tx = self._create_transaction("direct", payment_method_id=self.pix_method.id)
        tx._getnet_process_payment()
        self.assertEqual(tx.state, "error")
        self.assertEqual(tx.state_message, "Pix fora do ar")

    def test_boleto_at_the_checkout(self):
        tx = self._create_transaction(
            "direct",
            payment_method_id=self.boleto_method.id,
            boleto_instructions="Nao receber apos o vencimento",
        )
        tx._getnet_process_payment()
        payload = self._calls_to(const.BOLETO_PATH)[0]["payload"]
        due = fields.Date.context_today(tx) + timedelta(days=3)
        boleto = payload["boleto"]
        self.assertEqual(boleto["expiration_date"], due.strftime("%d/%m/%Y"))
        self.assertEqual(boleto["provider"], "santander")
        self.assertIsNone(boleto["our_number"])
        self.assertTrue(boleto["document_number"].isdigit())
        self.assertEqual(boleto["instructions"], "Nao receber apos o vencimento")
        self.assertEqual(payload["amount"], 100000)
        self.assertEqual(payload["customer"]["document_number"], "12345678909")
        self.assertEqual(tx.state, "pending")
        self.assertTrue(tx.is_boleto_payment)
        self.assertEqual(
            tx.digitable_line, "03399.27550 02500.000001 00000.101014 4 80750000001000"
        )
        self.assertEqual(tx.barcode, "03394807500000010009275502500000000000010101")
        self.assertEqual(tx.our_number, "0000000000001")
        self.assertEqual(tx.due_date, date(2026, 11, 16))
        self.assertTrue(tx.boleto_pdf)
        pdf_call = self._calls_to("/v1/payments/boleto/boleto-1/pdf")[0]
        self.assertEqual(pdf_call["method"], "GET")

    def test_boleto_without_pdf(self):
        pdf = "/v1/payments/boleto/boleto-1/pdf"
        tx = self._create_transaction("direct", payment_method_id=self.boleto_method.id)
        for answer in (
            GetnetApiError("no pdf"),
            fake_http_response(content=b"<html>"),
            fake_http_response(content=b""),
        ):
            self.responses[pdf] = answer
            tx._getnet_process_payment()
            self.assertEqual(tx.state, "pending")
            self.assertFalse(tx.boleto_pdf)
            tx.write({"state": "draft", "provider_reference": False})
        boleto = boleto_response()
        boleto["boleto"].pop("_links")
        self.responses[const.BOLETO_PATH] = boleto
        tx._getnet_process_payment()
        self.assertFalse(tx.boleto_pdf)

    def test_boleto_refused(self):
        self.responses[const.BOLETO_PATH] = GetnetApiError(
            "DATA EMISSAO MAIOR QUE A DATA VENCIMENTO", status_code=402
        )
        tx = self._create_transaction("direct", payment_method_id=self.boleto_method.id)
        tx._getnet_process_payment()
        self.assertEqual(tx.state, "error")

    def test_boleto_paid(self):
        tx = self._create_transaction("direct", payment_method_id=self.boleto_method.id)
        tx._getnet_process_payment()
        tx._handle_notification_data(
            "getnet",
            {
                "reference": tx.reference,
                "payment_type": "boleto",
                "payment_id": "boleto-1",
                "status": "PAID",
                "response": {"payment_id": "boleto-1"},
            },
        )
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx._getnet_kind(), "boleto")

    def test_error_notification_keeps_a_plain_message(self):
        tx = self._create_transaction("direct")
        data = tx._getnet_error_notification_data(GetnetApiError("down"), "credit")
        self.assertEqual(data["message"], "down")
        self.assertEqual(data["response"], {"credit": {}})
        data = tx._getnet_error_notification_data(
            GetnetApiError("down", payload={"details": ["x"]}), "credit"
        )
        self.assertIsNone(data["payment_id"])
