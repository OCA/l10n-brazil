# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re
from datetime import date
from unittest.mock import MagicMock, patch

import requests

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import (
    BARCODE,
    DOWNLOAD,
    PDF_URL,
    QR_TEXT,
    FakeResponse,
    PagseguroCommon,
    charge,
    fake_api,
    order,
)

TX_LOGGER = "odoo.addons.payment_pagseguro.models.payment_transaction"
PROVIDER_LOGGER = "odoo.addons.payment_pagseguro.models.payment_provider"
INTEREST = {
    "installments": 10,
    "installment_interest_amount": 12.56,
    "installment_interest_bearer": "customer",
}


@tagged("post_install", "-at_install")
class TestPagseguroCard(PagseguroCommon):
    def _pay(self, tx, answer, **kwargs):
        kwargs.setdefault("encrypted_card", "ENC")
        with fake_api(order(tx.reference, answer)) as api:
            tx._pagseguro_process_payment(**kwargs)
        return api

    def test_processing_values_of_the_card(self):
        values = self._processing_values(self._tx())
        self.assertEqual(values["pagseguro_method"], "card")
        self.assertEqual(values["pagseguro_public_key"], "PUBLIC-KEY")
        self.assertTrue(values["access_token"])
        self.assertNotIn("pagseguro_3ds", values)

    def test_processing_values_of_pix_and_boleto_have_no_card_data(self):
        for method, code in ((self.pix, "pix"), (self.boleto, "boleto")):
            values = self._processing_values(self._tx(method, reference=f"TX-{code}"))
            self.assertEqual(values["pagseguro_method"], code)
            self.assertNotIn("pagseguro_public_key", values)

    def test_other_providers_are_left_alone(self):
        tx = self._create_transaction(
            "direct",
            provider_id=self.dummy_provider.id,
            payment_method_id=self.env.ref("payment.payment_method_unknown").id,
        )
        values = self._processing_values(tx)
        self.assertNotIn("pagseguro_method", values)
        self.assertFalse(tx._get_specific_secret_keys())

    def test_3ds_data_when_the_issuer_supports_it(self):
        self.provider.pagseguro_3ds = "optional"
        tx = self._tx(**INTEREST)
        with fake_api({"session": "SESSION"}):
            values = self._processing_values(tx)
        three_ds = values["pagseguro_3ds"]
        self.assertEqual(three_ds["mode"], "optional")
        self.assertEqual(three_ds["session"], "SESSION")
        self.assertEqual(three_ds["env"], "SANDBOX")
        data = three_ds["data"]
        self.assertEqual(data["amount"], {"value": 11256, "currency": "BRL"})
        self.assertEqual(data["installments"], 10)
        self.assertEqual(
            data["customer"]["phones"],
            [{"country": "55", "area": "11", "number": "987654321", "type": "MOBILE"}],
        )
        self.assertEqual(data["billingAddress"]["postalCode"], "01001000")
        self.assertEqual(data["billingAddress"]["regionCode"], "SP")
        self.assertEqual(data["billingAddress"]["country"], "BRA")
        # The payer is not written in the log of the processing values.
        self.assertIn("pagseguro_3ds", tx._get_specific_secret_keys())

    def test_3ds_data_without_address_and_phone(self):
        self.provider.pagseguro_3ds = "required"
        self.partner.write(
            {
                "street_name": False,
                "street_number": False,
                "street": False,
                "mobile": False,
            }
        )
        with fake_api({"session": "SESSION"}):
            data = self._tx()._pagseguro_get_3ds_values()["data"]
        self.assertEqual(data["billingAddress"], {})
        self.assertEqual(data["customer"]["phones"], [])

    @mute_logger(PROVIDER_LOGGER)
    def test_3ds_session_failure(self):
        self.provider.pagseguro_3ds = "optional"
        with fake_api(FakeResponse({}, status=403)):
            values = self._processing_values(self._tx())
            self.assertFalse(values.get("pagseguro_3ds"))
        self.provider.pagseguro_3ds = "required"
        with fake_api(FakeResponse({}, status=403)):
            with self.assertRaises(ValidationError):
                self._processing_values(self._tx(reference="TX-2"))

    def test_card_in_a_single_installment(self):
        tx = self._tx()
        api = self._pay(tx, charge("TX-1", value=10000), card_holder="M SOUZA")
        self.assertEqual(api.paths(), [("POST", "orders")])
        payload = api.calls[0]["json"]
        self.assertEqual(payload["reference_id"], "TX-1")
        self.assertEqual(
            payload["customer"]["phones"],
            [{"country": "55", "area": "11", "number": "987654321", "type": "MOBILE"}],
        )
        self.assertEqual(payload["customer"]["tax_id"], "12345678909")
        self.assertEqual(payload["items"][0]["unit_amount"], 10000)
        address = payload["shipping"]["address"]
        self.assertEqual(address["postal_code"], "01001000")
        self.assertEqual(address["region_code"], "SP")
        self.assertNotIn("notification_urls", payload)
        sent = payload["charges"][0]
        self.assertEqual(sent["amount"], {"value": 10000, "currency": "BRL"})
        method = sent["payment_method"]
        self.assertEqual(method["type"], "CREDIT_CARD")
        self.assertEqual(method["installments"], 1)
        self.assertTrue(method["capture"])
        self.assertEqual(method["soft_descriptor"], "My Store Name Too")
        self.assertEqual(
            method["card"], {"encrypted": "ENC", "holder": {"name": "M SOUZA"}}
        )
        self.assertNotIn("authentication_method", method)
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.provider_reference, "CHAR_1")
        self.assertEqual(tx.acquirer_reference, "032416400102")
        self.assertEqual(tx.authorization_code, "A1B2C3")
        self.assertEqual(tx.card_brand_id.code, "visa")
        self.assertEqual(tx.installments, 1)

    def test_notification_url_is_sent_over_https(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "web.base.url", "https://erp.example.com"
        )
        tx = self._tx()
        api = self._pay(tx, charge("TX-1"))
        self.assertEqual(
            api.calls[0]["json"]["notification_urls"],
            ["https://erp.example.com/payment/pagseguro/webhook"],
        )

    def test_interest_of_the_issuer_is_sent_to_pagbank(self):
        tx = self._tx(**INTEREST)
        self.assertEqual(tx.amount_charged, 112.56)
        answer = charge(
            "TX-1",
            value=11256,
            installments=10,
            brand="mastercard",
            amount={
                "value": 11256,
                "currency": "BRL",
                "fees": {"buyer": {"interest": {"total": 1256, "installments": 10}}},
            },
        )
        api = self._pay(tx, answer)
        sent = api.calls[0]["json"]["charges"][0]
        self.assertEqual(
            sent["amount"],
            {
                "value": 11256,
                "currency": "BRL",
                "fees": {"buyer": {"interest": {"total": 1256, "installments": 10}}},
            },
        )
        self.assertEqual(sent["payment_method"]["installments"], 10)
        self.assertEqual(api.calls[0]["json"]["items"][0]["unit_amount"], 10000)
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.amount, 100.0)
        self.assertEqual(tx.amount_charged, 112.56)
        self.assertEqual(tx.installment_amount, 11.26)
        self.assertEqual(tx.installment_interest_amount, 12.56)
        self.assertEqual(tx.card_brand_id.code, "mastercard")

    def test_interest_of_the_company_is_not_sent(self):
        tx = self._tx(
            installments=6,
            installment_interest_amount=5.0,
            installment_interest_bearer="company",
        )
        api = self._pay(tx, charge("TX-1", installments=6))
        sent = api.calls[0]["json"]["charges"][0]
        self.assertEqual(sent["amount"], {"value": 10000, "currency": "BRL"})
        self.assertEqual(sent["payment_method"]["installments"], 6)
        self.assertEqual(tx.amount_charged, 100.0)
        self.assertEqual(tx.installment_interest_bearer, "company")

    def test_interest_charged_by_the_company_is_in_the_amount(self):
        tx = self._tx(
            amount=105.0,
            installments=12,
            installment_interest_amount=5.0,
            installment_interest_bearer="customer",
            installment_interest_charged_by="merchant",
        )
        api = self._pay(tx, charge("TX-1", value=10500, installments=12))
        sent = api.calls[0]["json"]["charges"][0]
        self.assertEqual(sent["amount"], {"value": 10500, "currency": "BRL"})
        self.assertEqual(tx.amount_charged, 105.0)

    def test_what_pagbank_reports_wins(self):
        tx = self._tx(**INTEREST)
        answer = charge(
            "TX-1",
            value=10800,
            installments=6,
            amount={
                "value": 10800,
                "fees": {"buyer": {"interest": {"total": 800, "installments": 6}}},
            },
        )
        self._pay(tx, answer)
        self.assertEqual(tx.installments, 6)
        self.assertEqual(tx.amount_charged, 108.0)
        self.assertEqual(tx.installment_interest_amount, 8.0)

    def test_3ds_authenticated_card(self):
        self.provider.pagseguro_3ds = "optional"
        tx = self._tx()
        answer = charge(
            "TX-1",
            payment_method={
                "authentication_method": {
                    "type": "THREEDS",
                    "status": "AUTHENTICATED",
                    "id": "3DS_1",
                }
            },
        )
        api = self._pay(tx, answer, authentication_id="3DS_1")
        method = api.calls[0]["json"]["charges"][0]["payment_method"]
        self.assertEqual(
            method["authentication_method"], {"type": "THREEDS", "id": "3DS_1"}
        )
        self.assertEqual(tx.pagseguro_authentication_status, "AUTHENTICATED")
        self.assertEqual(tx.state, "done")

    def test_3ds_not_authenticated_card_is_paid_and_recorded(self):
        self.provider.pagseguro_3ds = "optional"
        tx = self._tx()
        answer = charge(
            "TX-1",
            payment_method={
                "authentication_method": {
                    "type": "THREEDS",
                    "status": "NOT_AUTHENTICATED",
                }
            },
        )
        self._pay(tx, answer, authentication_id="3DS_2")
        self.assertEqual(tx.pagseguro_authentication_status, "NOT_AUTHENTICATED")
        self.assertEqual(tx.state, "done")

    def test_3ds_optional_goes_on_without_authentication(self):
        self.provider.pagseguro_3ds = "optional"
        tx = self._tx()
        api = self._pay(tx, charge("TX-1"))
        method = api.calls[0]["json"]["charges"][0]["payment_method"]
        self.assertNotIn("authentication_method", method)
        self.assertEqual(tx.state, "done")

    def test_3ds_required_refuses_a_card_without_authentication(self):
        self.provider.pagseguro_3ds = "required"
        tx = self._tx()
        with fake_api() as api:
            with self.assertRaisesRegex(ValidationError, "authenticated"):
                tx._pagseguro_process_payment(encrypted_card="ENC")
        self.assertFalse(api.calls)
        self.assertEqual(tx.state, "draft")

    def test_card_without_encrypted_data_is_refused(self):
        with self.assertRaisesRegex(ValidationError, "No card"):
            self._tx()._pagseguro_process_payment()

    def test_declined_card(self):
        tx = self._tx()
        answer = charge("TX-1", status="DECLINED")
        answer["payment_response"] = {"code": "10000", "message": "TRANSACAO NEGADA"}
        self._pay(tx, answer)
        self.assertEqual(tx.state, "error")
        self.assertIn("TRANSACAO NEGADA", tx.state_message)

    @mute_logger(PROVIDER_LOGGER)
    def test_gateway_error_leaves_the_transaction_draft(self):
        tx = self._tx()
        with fake_api(FakeResponse({"error_messages": [{"code": "1"}]}, status=400)):
            with self.assertRaises(ValidationError):
                tx._pagseguro_process_payment(encrypted_card="ENC")
        self.assertEqual(tx.state, "draft")

    def test_manual_capture_and_void(self):
        self.provider.capture_manually = True
        tx = self._tx(**INTEREST)
        api = self._pay(
            tx, charge("TX-1", status="AUTHORIZED", value=11256, installments=10)
        )
        self.assertFalse(
            api.calls[0]["json"]["charges"][0]["payment_method"]["capture"]
        )
        self.assertEqual(tx.state, "authorized")
        with fake_api(charge("TX-1", value=11256, installments=10)) as api:
            tx._send_capture_request()
        self.assertEqual(api.paths(), [("POST", "charges/CHAR_1/capture")])
        self.assertEqual(
            api.calls[0]["json"], {"amount": {"value": 11256, "currency": "BRL"}}
        )
        self.assertEqual(tx.state, "done")

        void_tx = self._tx(reference="TX-2")
        self._pay(void_tx, charge("TX-2", status="AUTHORIZED"))
        with fake_api(charge("TX-2", status="CANCELED")) as api:
            void_tx._send_void_request()
        self.assertEqual(api.paths(), [("POST", "charges/CHAR_1/cancel")])
        self.assertIsNone(api.calls[0]["json"])
        self.assertEqual(void_tx.state, "cancel")

    def test_authorized_without_manual_capture_is_an_error(self):
        tx = self._tx()
        self._pay(tx, charge("TX-1", status="AUTHORIZED"))
        self.assertEqual(tx.state, "error")
        self.assertIn("could not be captured", tx.state_message)

    def test_other_providers_requests_are_left_alone(self):
        tx = self._create_transaction(
            "direct",
            provider_id=self.dummy_provider.id,
            payment_method_id=self.env.ref("payment.payment_method_unknown").id,
        )
        with fake_api() as api:
            tx._send_capture_request()
            tx._send_void_request()
            tx._process_notification_data({})
        self.assertFalse(api.calls)

    def test_full_refund_gives_back_what_the_payer_paid(self):
        tx = self._tx(**INTEREST)
        self._pay(tx, charge("TX-1", value=11256, installments=10))
        with fake_api(charge("TX-1", status="CANCELED", value=11256)) as api:
            refund_tx = tx._send_refund_request()
        self.assertEqual(api.paths(), [("POST", "charges/CHAR_1/cancel")])
        self.assertEqual(
            api.calls[0]["json"], {"amount": {"value": 11256, "currency": "BRL"}}
        )
        self.assertEqual(refund_tx.state, "done")
        self.assertEqual(refund_tx.amount, -100.0)

    def test_partial_refund(self):
        tx = self._tx(**INTEREST)
        self._pay(tx, charge("TX-1", value=11256, installments=10))
        with fake_api(charge("TX-1", status="PAID", value=11256)) as api:
            refund_tx = tx._send_refund_request(amount_to_refund=30.0)
        self.assertEqual(
            api.calls[0]["json"], {"amount": {"value": 3000, "currency": "BRL"}}
        )
        self.assertEqual(refund_tx.state, "done")

    def test_refused_refund(self):
        tx = self._tx()
        self._pay(tx, charge("TX-1"))
        with fake_api(charge("TX-1", status="DECLINED")):
            refund_tx = tx._send_refund_request()
        self.assertEqual(refund_tx.state, "error")


@tagged("post_install", "-at_install")
class TestPagseguroPixAndBoleto(PagseguroCommon):
    def _pay(self, tx, answer, **order_values):
        data = order(tx.reference, answer)
        data.update(order_values)
        with fake_api(data) as api:
            tx._pagseguro_process_payment()
        return api

    def _pix_charge(self, reference="TX-1", **extra):
        return charge(
            reference,
            status="WAITING",
            method="PIX",
            payment_method={"pix": {"expiration_date": "2026-08-06T20:14:00Z"}},
            **extra,
        )

    def test_pix_of_the_checkout(self):
        tx = self._tx(self.pix)
        api = self._pay(tx, self._pix_charge(qr_code={"id": "QRCO_1", "text": QR_TEXT}))
        sent = api.calls[0]["json"]["charges"][0]
        self.assertEqual(sent["payment_method"]["type"], "PIX")
        self.assertRegex(
            sent["payment_method"]["pix"]["expiration_date"],
            r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$",
        )
        self.assertNotIn("card", sent["payment_method"])
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.pix_copia_cola, QR_TEXT)
        self.assertEqual(tx.txid, "QRCO_1")
        self.assertEqual(tx.due_date, date(2026, 8, 6))
        self.assertTrue(tx.is_boleto_payment)

    def test_pix_code_at_the_order(self):
        tx = self._tx(self.pix)
        self._pay(tx, self._pix_charge(), qr_codes=[{"id": "QRCO_2", "text": QR_TEXT}])
        self.assertEqual(tx.pix_copia_cola, QR_TEXT)
        self.assertEqual(tx.txid, "QRCO_2")

    def test_pix_without_code_stays_pending(self):
        tx = self._tx(self.pix)
        self._pay(tx, self._pix_charge())
        self.assertEqual(tx.state, "pending")
        self.assertFalse(tx.pix_copia_cola)

    def test_pix_declined(self):
        tx = self._tx(self.pix)
        answer = charge("TX-1", status="DECLINED", method="PIX")
        self._pay(tx, answer)
        self.assertEqual(tx.state, "error")

    def test_customer_data_must_be_complete_without_leaking_it(self):
        self.partner.email = False
        for method in (self.pix, self.boleto):
            tx = self._tx(method, reference=f"TX-{method.code}")
            with fake_api() as api:
                with self.assertRaises(ValidationError) as caught:
                    tx._pagseguro_process_payment()
            message = str(caught.exception)
            self.assertIn("email", message)
            self.assertNotIn("12345678909", message)
            self.assertNotIn("Maria", message)
            self.assertFalse(api.calls)

    def _boleto_charge(self, **extra):
        return charge(
            "TX-1",
            status="WAITING",
            method="BOLETO",
            payment_method={
                "boleto": {
                    "id": "BOL-1",
                    "barcode": BARCODE,
                    "formatted_barcode": "08197.08108 00100.000017",
                    "due_date": "2026-12-10",
                }
            },
            links=[
                {"rel": "SELF", "href": PDF_URL, "media": "application/pdf"},
                {"rel": "SELF", "href": PDF_URL[:-3] + "png", "media": "image/png"},
            ],
            **extra,
        )

    def test_boleto_of_the_checkout(self):
        tx = self._tx(self.boleto, boleto_instructions="Line A\n\nLine B\nLine C")
        pdf = MagicMock(content=b"%PDF-1")
        with patch(DOWNLOAD, return_value=pdf) as download:
            api = self._pay(tx, self._boleto_charge())
        download.assert_called_once_with(PDF_URL, timeout=20)
        boleto = api.calls[0]["json"]["charges"][0]["payment_method"]["boleto"]
        self.assertEqual(boleto["template"], "cobranca")
        self.assertEqual(boleto["days_until_expiration"], "30")
        self.assertGreaterEqual(boleto["due_date"], str(date.today()))
        self.assertEqual(boleto["holder"]["tax_id"], "12345678909")
        self.assertEqual(boleto["holder"]["email"], "maria@example.com")
        self.assertEqual(boleto["holder"]["address"]["postal_code"], "01001000")
        self.assertEqual(
            boleto["instruction_lines"], {"line_1": "Line A", "line_2": "Line B"}
        )
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.digitable_line, BARCODE)
        self.assertEqual(tx.our_number, "BOL-1")
        self.assertEqual(tx.due_date, date(2026, 12, 10))
        self.assertTrue(tx.boleto_pdf)
        self.assertEqual(tx.provider_technical_info, PDF_URL)
        self.assertTrue(tx._l10n_br_shows_payment_instructions())

    def test_boleto_without_instructions_and_address(self):
        self.partner.write(
            {"street_name": False, "street_number": False, "street": False}
        )
        tx = self._tx(self.boleto)
        with patch(DOWNLOAD, return_value=MagicMock(content=b"%PDF-1")):
            api = self._pay(tx, self._boleto_charge())
        boleto = api.calls[0]["json"]["charges"][0]["payment_method"]["boleto"]
        self.assertNotIn("address", boleto["holder"])
        self.assertEqual(
            boleto["instruction_lines"]["line_1"], "Pay until the due date"
        )
        self.assertNotIn("shipping", api.calls[0]["json"])

    def test_boleto_due_date_is_never_in_the_past(self):
        tx = self._tx(self.boleto, due_date=date(2020, 1, 1))
        with patch(DOWNLOAD, return_value=MagicMock(content=b"x")):
            api = self._pay(tx, self._boleto_charge())
        boleto = api.calls[0]["json"]["charges"][0]["payment_method"]["boleto"]
        self.assertGreaterEqual(boleto["due_date"], "2026-01-01")
        self.assertGreater(boleto["due_date"], "2020-01-01")

    @mute_logger(TX_LOGGER)
    def test_boleto_stays_valid_without_the_pdf(self):
        tx = self._tx(self.boleto)
        error = requests.exceptions.ConnectionError()
        with patch(DOWNLOAD, side_effect=error):
            self._pay(tx, self._boleto_charge())
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.digitable_line, BARCODE)
        self.assertFalse(tx.boleto_pdf)

    def test_pdf_over_a_plain_link_is_not_downloaded(self):
        tx = self._tx(self.boleto)
        answer = self._boleto_charge()
        answer["links"] = [
            {
                "rel": "SELF",
                "href": "http://boleto.test/a.pdf",
                "media": "application/pdf",
            }
        ]
        with patch(DOWNLOAD) as download:
            self._pay(tx, answer)
        download.assert_not_called()
        self.assertFalse(tx.boleto_pdf)

    def test_boleto_without_barcode_stays_pending(self):
        tx = self._tx(self.boleto)
        answer = self._boleto_charge()
        answer["payment_method"]["boleto"] = {}
        self._pay(tx, answer)
        self.assertEqual(tx.state, "pending")
        self.assertFalse(tx.digitable_line)

    def test_payment_method_not_supported(self):
        tx = self._tx(self.env.ref("payment.payment_method_unknown"))
        with self.assertRaisesRegex(ValidationError, "not supported"):
            tx._pagseguro_process_payment()


@tagged("post_install", "-at_install")
class TestPagseguroNotifications(PagseguroCommon):
    def _notify(self, data):
        return self.env["payment.transaction"]._handle_notification_data(
            "pagseguro", data
        )

    def _pending_pix(self):
        tx = self._tx(self.pix)
        tx._set_pending()
        tx.provider_reference = "CHAR_1"
        return tx

    def test_paid_notification_settles_the_transaction(self):
        tx = self._pending_pix()
        data = order("TX-1", charge("TX-1", method="PIX", value=10000))
        self.assertEqual(self._notify(data), tx)
        self.assertEqual(tx.state, "done")

    def test_repeated_notification_is_ignored(self):
        tx = self._pending_pix()
        data = order("TX-1", charge("TX-1", method="PIX"))
        self._notify(data)
        changed = tx.last_state_change
        self._notify(data)
        self._notify(order("TX-1", charge("TX-1", status="CANCELED", method="PIX")))
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.last_state_change, changed)

    def test_charge_level_notification_of_a_boleto(self):
        tx = self._tx(self.boleto)
        tx._set_pending()
        self._notify(charge("TX-1", status="PAID", method="BOLETO"))
        self.assertEqual(tx.state, "done")

    def test_notification_with_only_the_id_asks_pagbank(self):
        tx = self._pending_pix()
        with fake_api(charge("TX-1", method="PIX")) as api:
            self._notify({"id": "CHAR_1"})
        self.assertEqual(api.paths(), [("GET", "charges/CHAR_1")])
        self.assertEqual(tx.state, "done")

    @mute_logger(PROVIDER_LOGGER)
    def test_notification_that_pagbank_cannot_complete(self):
        self._pending_pix()
        with fake_api({"id": "CHAR_1"}):
            with self.assertRaisesRegex(ValidationError, "missing status"):
                self._notify({"id": "CHAR_1"})

    def test_notification_without_reference_or_unknown(self):
        with self.assertRaisesRegex(ValidationError, "missing reference"):
            self._notify({"foo": "bar"})
        with self.assertRaisesRegex(ValidationError, "No transaction found"):
            self._notify(order("NOPE", charge("NOPE")))
        with self.assertRaisesRegex(ValidationError, "No transaction found"):
            self._notify({"id": "CHAR_404", "status": "PAID"})

    def test_notification_without_charge(self):
        tx = self._tx()
        with self.assertRaisesRegex(ValidationError, "without any charge"):
            tx._process_notification_data({"response": {"foo": 1}})

    def test_intermediate_and_final_states(self):
        tx = self._tx(self.pix)
        self._notify(order("TX-1", charge("TX-1", status="IN_ANALYSIS", method="PIX")))
        self.assertEqual(tx.state, "pending")
        self._notify(order("TX-1", charge("TX-1", status="WAITING", method="PIX")))
        self.assertEqual(tx.state, "pending")
        self._notify(order("TX-1", charge("TX-1", status="CANCELED", method="PIX")))
        self.assertEqual(tx.state, "cancel")

    def test_authorized_notification(self):
        self.provider.capture_manually = True
        tx = self._tx()
        tx._set_pending()
        self._notify(order("TX-1", charge("TX-1", status="AUTHORIZED")))
        self.assertEqual(tx.state, "authorized")

    @mute_logger(TX_LOGGER)
    def test_invalid_status(self):
        tx = self._tx()
        self._notify(order("TX-1", charge("TX-1", status="WEIRD")))
        self.assertEqual(tx.state, "error")
        self.assertIn("invalid status", tx.state_message)

    def test_notification_is_found_by_the_charge_id(self):
        tx = self._pending_pix()
        self._notify(charge("", method="PIX") | {"reference_id": None})
        self.assertEqual(tx.state, "done")

    def test_pix_expiration_is_recorded_as_a_date(self):
        tx = self._tx(self.pix)
        tx._set_pending()
        data = order(
            "TX-1",
            charge(
                "TX-1",
                status="WAITING",
                method="PIX",
                payment_method={"pix": {"expiration_date": "2026-09-01T10:00:00Z"}},
                qr_code={"id": "QRCO_9", "text": QR_TEXT},
            ),
        )
        self._notify(data)
        self.assertEqual(tx.due_date, date(2026, 9, 1))
        self.assertTrue(re.match(r"^0002", tx.pix_copia_cola))
