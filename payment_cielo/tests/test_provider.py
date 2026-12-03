# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
from unittest.mock import MagicMock, patch

import requests

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import CieloCommon

REQUESTS = "odoo.addons.payment_cielo.models.payment_provider.requests"


def fake_response(status=200, body=None, text=""):
    response = MagicMock()
    response.status_code = status
    response.content = b"x" if body is not None or text else b""
    response.text = text
    if body is None and text:
        response.json.side_effect = ValueError("not json")
    else:
        response.json.return_value = body
    if status >= 400:
        response.raise_for_status.side_effect = requests.exceptions.HTTPError()
    return response


@tagged("post_install", "-at_install")
class TestProvider(CieloCommon):
    def test_features(self):
        self.assertTrue(self.cielo.support_installments)
        self.assertTrue(self.cielo.support_tokenization)
        self.assertEqual(self.cielo.support_refund, "partial")
        self.assertEqual(self.cielo.support_manual_capture, "full_only")
        self.assertFalse(self.dummy_provider.support_installments)

    def test_only_brl(self):
        self.assertEqual(self.cielo._get_supported_currencies().mapped("name"), ["BRL"])
        self.assertEqual(self.cielo._get_validation_amount(), 1.0)

    def test_default_payment_methods(self):
        codes = self.cielo._get_default_payment_method_codes()
        self.assertLessEqual({"card", "pix", "boleto", "elo", "visa"}, codes)
        self.assertIn(self.pix, self.cielo.payment_method_ids)
        self.assertIn(self.boleto, self.cielo.payment_method_ids)

    def test_environment_and_urls(self):
        self.assertIn("sandbox", self.cielo._cielo_get_api_url())
        self.assertIn("apiquerysandbox", self.cielo._cielo_get_api_url(query=True))
        self.cielo.state = "enabled"
        self.assertEqual(
            self.cielo._cielo_get_api_url(), "https://api.cieloecommerce.cielo.com.br"
        )
        self.assertEqual(
            self.cielo._cielo_get_api_url(query=True),
            "https://apiquery.cieloecommerce.cielo.com.br",
        )

    def test_missing_credentials(self):
        self.cielo.write({"cielo_merchant_key": False, "state": "disabled"})
        with self.assertRaises(ValidationError):
            self.cielo._cielo_get_api_headers()

    def test_request_ok_and_empty_body(self):
        with patch(REQUESTS) as requests_mock:
            requests_mock.request.return_value = fake_response(body={"a": 1})
            self.assertEqual(self.cielo._cielo_make_request("/1/sales", {}), {"a": 1})
            _args, kwargs = requests_mock.request.call_args
            self.assertEqual(
                kwargs["headers"]["MerchantId"], self.cielo.cielo_merchant_id
            )
            requests_mock.request.return_value = fake_response()
            self.assertEqual(self.cielo._cielo_make_request("/1/sales"), {})

    @mute_logger("odoo.addons.payment_cielo.models.payment_provider")
    def test_request_errors(self):
        payload = {"Payment": {"CreditCard": {"SecurityCode": "123"}}}
        with patch(REQUESTS) as requests_mock:
            requests_mock.exceptions = requests.exceptions
            requests_mock.request.return_value = fake_response(
                400,
                body=[
                    {"Code": 126, "Message": "Credit Card Expiration Date is invalid"}
                ],
            )
            with self.assertRaises(ValidationError) as error:
                self.cielo._cielo_make_request("/1/sales", payload)
            self.assertIn("126", str(error.exception))
            requests_mock.request.return_value = fake_response(500, text="boom" * 100)
            with self.assertRaises(ValidationError):
                self.cielo._cielo_make_request("/1/sales", payload)
            requests_mock.request.return_value = fake_response(text="<html>")
            with self.assertRaises(ValidationError):
                self.cielo._cielo_make_request("/1/sales", payload)
            requests_mock.request.side_effect = requests.exceptions.ConnectionError()
            with self.assertRaises(ValidationError):
                self.cielo._cielo_make_request("/1/sales", payload)

    def test_error_message(self):
        message = self.cielo._cielo_get_error_message
        self.assertEqual(message(fake_response(400, body={"x": 1})), "{'x': 1}")
        self.assertEqual(len(message(fake_response(400, text="a" * 500))), 200)
        # The authentication errors of Cielo come without a body.
        self.assertIn("Merchant Key", message(fake_response(401)))
        self.assertEqual(message(fake_response(503)), "HTTP 503")

    def test_get_payment_uses_the_query_api(self):
        with patch(
            "odoo.addons.payment_cielo.models.payment_provider.PaymentProvider."
            "_cielo_make_request",
            return_value={},
        ) as request:
            self.cielo._cielo_get_payment("abc")
        request.assert_called_once_with("/1/sales/abc", method="GET", query=True)

    def test_inline_form_values(self):
        self.assertEqual(
            json.loads(self.cielo._cielo_get_inline_form_values()),
            {"three_ds": False, "three_ds_required": False},
        )
        self.cielo.cielo_3ds_mode = "required"
        self.assertEqual(
            json.loads(self.cielo._cielo_get_inline_form_values()),
            {"three_ds": True, "three_ds_required": True},
        )

    def test_3ds_access_token(self):
        self.cielo.write(
            {
                "cielo_3ds_mode": "optional",
                "cielo_3ds_client_id": "client",
                "cielo_3ds_client_secret": "secret",
                "cielo_establishment_code": "1006993068",
                "cielo_mcc": "5999",
            }
        )
        with patch(REQUESTS) as requests_mock:
            response = fake_response(
                body={"access_token": "jwt", "token_type": "bearer"}
            )
            requests_mock.post.return_value = response
            self.assertEqual(self.cielo._cielo_get_3ds_access_token(), "jwt")
            args, kwargs = requests_mock.post.call_args
            self.assertEqual(args[0], "https://mpisandbox.braspag.com.br/v2/auth/token")
            self.assertEqual(kwargs["auth"], ("client", "secret"))
            self.assertEqual(kwargs["json"]["EstablishmentCode"], "1006993068")
            self.assertEqual(kwargs["json"]["MCC"], "5999")
            self.assertTrue(kwargs["json"]["MerchantName"])
            response.json.return_value = {}
            with self.assertRaises(ValidationError):
                self.cielo._cielo_get_3ds_access_token()

    @mute_logger("odoo.addons.payment_cielo.models.payment_provider")
    def test_3ds_access_token_errors(self):
        with self.assertRaises(ValidationError):
            self.cielo._cielo_get_3ds_access_token()  # no credentials
        self.cielo.write(
            {
                "cielo_3ds_client_id": "client",
                "cielo_3ds_client_secret": "secret",
                "cielo_establishment_code": "1006993068",
            }
        )
        with patch(REQUESTS) as requests_mock:
            requests_mock.exceptions = requests.exceptions
            requests_mock.post.return_value = fake_response(401, body={})
            with self.assertRaises(ValidationError):
                self.cielo._cielo_get_3ds_access_token()
