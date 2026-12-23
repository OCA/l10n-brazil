# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import hashlib

import requests

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import FakeResponse, PagseguroCommon, fake_api

LOGGER = "odoo.addons.payment_pagseguro.models.payment_provider"


@tagged("post_install", "-at_install")
class TestPagseguroProvider(PagseguroCommon):
    def test_feature_support(self):
        self.assertTrue(self.provider.support_installments)
        self.assertEqual(self.provider.support_refund, "partial")
        self.assertEqual(self.provider.support_manual_capture, "full_only")
        self.assertFalse(self.provider.support_tokenization)

    def test_data_record(self):
        record = self.env.ref("payment_pagseguro.payment_provider_pagseguro")
        codes = set(record.payment_method_ids.mapped("code"))
        self.assertTrue({"card", "visa", "elo", "pix", "boleto"} <= codes)
        self.assertEqual(record.module_id.name, "payment_pagseguro")
        self.assertEqual(
            record._get_default_payment_method_codes(),
            {
                "card",
                "pix",
                "boleto",
                "visa",
                "mastercard",
                "amex",
                "diners",
                "elo",
                "hipercard",
            },
        )
        self.assertFalse(self.dummy_provider._get_default_payment_method_codes())

    def test_only_brl(self):
        names = self.provider._get_supported_currencies().mapped("name")
        self.assertEqual(names, ["BRL"])
        other = self.dummy_provider
        self.assertGreater(len(other._get_supported_currencies()), 1)

    def test_urls_follow_the_state(self):
        self.assertEqual(
            self.provider._pagseguro_get_api_url(), "https://sandbox.api.pagseguro.com"
        )
        self.assertEqual(self.provider._pagseguro_get_sdk_env(), "SANDBOX")
        self.provider.state = "enabled"
        self.assertEqual(
            self.provider._pagseguro_get_api_url(), "https://api.pagseguro.com"
        )
        self.assertEqual(self.provider._pagseguro_get_sdk_env(), "PROD")

    def test_webhook_url_only_https(self):
        self.env["ir.config_parameter"].sudo().set_param(
            "web.base.url", "http://localhost:8069"
        )
        self.assertFalse(self.provider._pagseguro_get_webhook_url())
        self.env["ir.config_parameter"].sudo().set_param(
            "web.base.url", "https://erp.example.com"
        )
        self.assertEqual(
            self.provider._pagseguro_get_webhook_url(),
            "https://erp.example.com/payment/pagseguro/webhook",
        )

    def test_request_headers_and_url(self):
        with fake_api({"ok": True}) as api:
            result = self.provider._pagseguro_make_request("/orders", {"a": 1})
        self.assertEqual(result, {"ok": True})
        self.assertEqual(
            api.calls[0]["url"], "https://sandbox.api.pagseguro.com/orders"
        )

    def test_request_without_token(self):
        self.provider.write({"state": "disabled", "pagseguro_token": False})
        with self.assertRaisesRegex(ValidationError, "token is not configured"):
            self.provider._pagseguro_get_api_headers()

    @mute_logger(LOGGER)
    def test_api_error_message_has_no_payload(self):
        error = {
            "error_messages": [
                {
                    "code": "40002",
                    "description": "invalid_parameter",
                    "parameter_name": "customer.tax_id",
                }
            ]
        }
        payload = {"customer": {"tax_id": "12345678909", "email": "a@b.com"}}
        with fake_api(FakeResponse(error, status=400)):
            with self.assertRaises(ValidationError) as caught:
                self.provider._pagseguro_make_request("/orders", payload)
        message = str(caught.exception)
        self.assertIn("40002", message)
        self.assertIn("customer.tax_id", message)
        self.assertNotIn("12345678909", message)

    @mute_logger(LOGGER)
    def test_api_error_without_details(self):
        with fake_api(FakeResponse(None, status=500, text="<html>boom</html>")):
            with self.assertRaisesRegex(ValidationError, "HTTP 500"):
                self.provider._pagseguro_make_request("/orders", {})
        with fake_api(FakeResponse({"unexpected": 1}, status=400)):
            with self.assertRaisesRegex(ValidationError, "HTTP 400"):
                self.provider._pagseguro_make_request("/orders", {})

    @mute_logger(LOGGER)
    def test_connection_error(self):
        with fake_api(requests.exceptions.ConnectionError()):
            with self.assertRaisesRegex(ValidationError, "Could not establish"):
                self.provider._pagseguro_make_request("/orders", {})

    @mute_logger(LOGGER)
    def test_unexpected_responses(self):
        with fake_api(FakeResponse(None, text="<html>")):
            with self.assertRaisesRegex(ValidationError, "unexpected response"):
                self.provider._pagseguro_make_request("/orders", {})
        with fake_api(FakeResponse(None, status=204)):
            self.assertEqual(self.provider._pagseguro_make_request("/x", {}), {})

    def test_public_key_is_read_once_and_kept(self):
        self.provider.pagseguro_public_key = False
        with fake_api({"public_key": "KEY-1"}) as api:
            self.assertEqual(self.provider._pagseguro_get_public_key(), "KEY-1")
            self.assertEqual(self.provider._pagseguro_get_public_key(), "KEY-1")
        self.assertEqual(api.paths(), [("GET", "public-keys/card")])

    @mute_logger(LOGGER)
    def test_public_key_is_created_when_none_exists(self):
        self.provider.pagseguro_public_key = False
        with fake_api(FakeResponse({}, status=404), {"public_key": "KEY-2"}) as api:
            self.assertEqual(self.provider._pagseguro_get_public_key(), "KEY-2")
        self.assertEqual(
            api.paths(), [("GET", "public-keys/card"), ("POST", "public-keys")]
        )
        self.assertEqual(api.calls[1]["json"], {"type": "card"})

    def test_public_key_without_answer(self):
        self.provider.pagseguro_public_key = False
        with fake_api({}):
            with self.assertRaisesRegex(ValidationError, "No public key"):
                self.provider._pagseguro_get_public_key()

    def test_public_key_goes_with_the_token_and_the_state(self):
        self.assertEqual(self.provider.pagseguro_public_key, "PUBLIC-KEY")
        self.provider.pagseguro_token = "OTHER"
        self.assertFalse(self.provider.pagseguro_public_key)
        self.provider.pagseguro_public_key = "KEY"
        self.provider.state = "enabled"
        self.assertFalse(self.provider.pagseguro_public_key)

    def test_3ds_session(self):
        with fake_api({"session": "SESSION", "expires_at": 1}) as api:
            self.assertEqual(self.provider._pagseguro_create_3ds_session(), "SESSION")
        self.assertEqual(
            api.calls[0]["url"],
            "https://sandbox.sdk.pagseguro.com/checkout-sdk/sessions",
        )
        with fake_api({}):
            with self.assertRaisesRegex(ValidationError, "3D Secure session"):
                self.provider._pagseguro_create_3ds_session()

    def test_signature(self):
        body = '{"id":"CHAR_1"}'
        good = hashlib.sha256(f"TOKEN-{body}".encode()).hexdigest()
        self.assertTrue(self.provider._pagseguro_check_signature(body, good))
        self.assertTrue(self.provider._pagseguro_check_signature(body, good.upper()))
        self.assertFalse(self.provider._pagseguro_check_signature(body + " ", good))
        self.assertFalse(self.provider._pagseguro_check_signature(body, ""))
        self.assertFalse(self.provider._pagseguro_check_signature(body, None))
        self.provider.write({"state": "disabled", "pagseguro_token": False})
        self.assertFalse(self.provider._pagseguro_check_signature(body, good))
