# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
from unittest.mock import Mock, patch

import requests

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import AsaasCommon

REQUESTS = "odoo.addons.payment_asaas.models.payment_provider.requests.request"


@tagged("post_install", "-at_install")
class TestProvider(AsaasCommon):
    def test_feature_support(self):
        self.assertEqual(self.provider.support_refund, "partial")
        self.assertEqual(self.provider.support_manual_capture, "full_only")
        self.assertTrue(self.provider.support_tokenization)
        self.assertTrue(self.provider.support_installments)
        self.assertFalse(self.dummy_provider.support_installments)

    def test_only_brl(self):
        currencies = self.provider._get_supported_currencies()
        self.assertEqual(currencies.mapped("name"), ["BRL"])

    def test_default_payment_methods(self):
        codes = self.provider._get_default_payment_method_codes()
        self.assertIn("card", codes)
        self.assertIn("visa", codes)
        self.assertEqual(self.dummy_provider._get_default_payment_method_codes(), set())

    def test_validation_is_not_offered(self):
        args = (self.company_id, self.partner.id, 0.0)
        providers = self.env["payment.provider"]._get_compatible_providers(
            *args, currency_id=self.currency.id, is_validation=True
        )
        self.assertNotIn(self.provider, providers)
        providers = self.env["payment.provider"]._get_compatible_providers(
            self.company_id, self.partner.id, 100.0, currency_id=self.currency.id
        )
        self.assertIn(self.provider, providers)

    def test_webhook_url(self):
        self.assertTrue(
            self.provider.asaas_webhook_url.endswith("/payment/asaas/webhook")
        )
        self.assertFalse(self.dummy_provider.asaas_webhook_url)

    def test_api_url_follows_the_state(self):
        self.assertIn("api-sandbox", self.provider._asaas_get_api_url())
        self.provider.state = "enabled"
        self.assertEqual(self.provider._asaas_get_api_url(), "https://api.asaas.com/v3")

    def test_request_authentication_and_url(self):
        response = Mock(ok=True, status_code=200)
        response.json.return_value = {"id": "cus_9"}
        with patch(REQUESTS, return_value=response) as request:
            content = self.provider._asaas_make_request(
                "/customers", method="GET", params={"cpfCnpj": "1"}
            )
        self.assertEqual(content, {"id": "cus_9"})
        args, kwargs = request.call_args
        self.assertEqual(args[0], "GET")
        self.assertEqual(args[1], "https://api-sandbox.asaas.com/v3/customers")
        self.assertEqual(kwargs["headers"]["access_token"], "$aact_hmlg_key")
        self.assertTrue(kwargs["headers"]["User-Agent"])
        self.assertEqual(kwargs["params"], {"cpfCnpj": "1"})

    def test_request_error_message(self):
        response = Mock(ok=False, status_code=400)
        response.json.return_value = {
            "errors": [{"code": "invalid_creditCard", "description": "Declined"}]
        }
        with patch(REQUESTS, return_value=response):
            with self.assertRaisesRegex(ValidationError, "Declined"):
                self.provider._asaas_make_request("/payments", payload={})

    def test_request_error_without_json(self):
        response = Mock(ok=False, status_code=502)
        response.json.side_effect = ValueError()
        with patch(REQUESTS, return_value=response):
            with self.assertRaisesRegex(ValidationError, "communication"):
                self.provider._asaas_make_request("/payments", payload={})

    @mute_logger("odoo.addons.payment_asaas.models.payment_provider")
    def test_request_connection_error(self):
        with patch(REQUESTS, side_effect=requests.exceptions.ConnectionError()):
            with self.assertRaisesRegex(ValidationError, "connection"):
                self.provider._asaas_make_request("/payments", payload={})

    def test_card_data_never_reaches_the_log(self):
        response = Mock(ok=True, status_code=200)
        response.json.return_value = {"creditCard": {"creditCardToken": "tok-secret"}}
        payload = {
            "creditCard": {
                "holderName": "Maria Souza",
                "number": "4111111111111111",
                "expiryMonth": "12",
                "expiryYear": "2030",
                "ccv": "987",
            },
            "creditCardHolderInfo": {
                "name": "Maria Souza",
                "cpfCnpj": "12345678909",
                "email": "maria@example.com",
                "postalCode": "01001000",
            },
        }
        with patch(REQUESTS, return_value=response):
            with self.assertLogs("odoo.addons.payment_asaas", logging.INFO) as logs:
                self.provider._asaas_make_request("/payments", payload=payload)
        text = "\n".join(logs.output)
        for secret in (
            "4111111111111111",
            "Maria",
            "987",
            "12345678909",
            "maria@example.com",
            "01001000",
            "tok-secret",
            "$aact_hmlg_key",
        ):
            self.assertNotIn(secret, text)
        self.assertIn("***1111", text)

    def test_customer_found_by_document(self):
        calls = self._mock_api({("GET", "/customers"): {"data": [{"id": "cus_7"}]}})
        payer = self.partner._l10n_br_payment_payer_data()
        self.assertEqual(self.provider._asaas_get_or_create_customer(payer), "cus_7")
        self.assertEqual(calls[0][3]["cpfCnpj"], "12345678909")
        self.assertEqual(len(calls), 1)

    def test_customer_created_when_unknown(self):
        calls = self._mock_api(
            {
                ("GET", "/customers"): {"data": []},
                ("POST", "/customers"): {"id": "cus_8"},
            }
        )
        payer = self.partner._l10n_br_payment_payer_data()
        self.assertEqual(self.provider._asaas_get_or_create_customer(payer), "cus_8")
        values = calls[1][2]
        self.assertEqual(values["cpfCnpj"], "12345678909")
        self.assertEqual(values["postalCode"], "01001000")
        self.assertEqual(values["mobilePhone"], "11987654321")
        self.assertTrue(values["notificationDisabled"])
        self.assertNotIn("complement", values)

    def test_customer_without_id_is_an_error(self):
        self._mock_api(
            {("GET", "/customers"): {"data": []}, ("POST", "/customers"): {}}
        )
        payer = self.partner._l10n_br_payment_payer_data()
        with self.assertRaises(ValidationError):
            self.provider._asaas_get_or_create_customer(payer)
