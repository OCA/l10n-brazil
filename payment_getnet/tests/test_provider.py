# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

import requests

from odoo.tests import tagged
from odoo.tools import mute_logger

from .. import const
from ..models import payment_provider
from ..utils import GetnetApiError, redact_getnet
from .common import GetnetBase, GetnetCommon, fake_http_response

REQUESTS = "odoo.addons.payment_getnet.models.payment_provider.requests.request"
MODULE_LOG = "odoo.addons.payment_getnet.models.payment_provider"
PROVIDER_PATH = "odoo.addons.payment_getnet.models.payment_provider.PaymentProvider"


@tagged("post_install", "-at_install")
class TestGetnetProvider(GetnetCommon):
    def test_feature_support(self):
        self.assertTrue(self.getnet.support_installments)
        self.assertEqual(self.getnet.support_refund, "full_only")
        self.assertEqual(self.getnet.support_manual_capture, "full_only")
        self.assertFalse(self.getnet.support_tokenization)

    def test_other_providers_keep_their_features(self):
        self.assertFalse(self.dummy_provider.support_installments)
        self.assertGreater(len(self.dummy_provider._get_supported_currencies()), 1)
        self.assertFalse(self.dummy_provider._get_default_payment_method_codes())

    def test_supported_currencies(self):
        self.assertEqual(
            self.getnet._get_supported_currencies().mapped("name"), ["BRL"]
        )

    def test_default_payment_methods(self):
        self.assertEqual(
            self.getnet._get_default_payment_method_codes(),
            const.DEFAULT_PAYMENT_METHOD_CODES,
        )
        codes = set(self.getnet.payment_method_ids.mapped("code"))
        self.assertTrue({"card", "visa", "pix", "boleto"} <= codes)

    def test_base_url(self):
        self.assertEqual(
            self.getnet._getnet_get_base_url(), "https://api-homologacao.getnet.com.br"
        )
        self.getnet.state = "enabled"
        self.assertEqual(
            self.getnet._getnet_get_base_url(), "https://api.getnet.com.br"
        )
        self.getnet.state = "test"

    def test_redact_getnet(self):
        payload = {
            "credit": {
                "card": {
                    "number_token": "abcdef1234",
                    "security_code": "987",
                    "cardholder_name": "JOAO DA SILVA",
                    "expiration_month": "07",
                }
            },
            "customer": {"document_number": "12345678909"},
            "additional_data": {"qr_code": "0002010102"},
            "amount": 100,
        }
        text = str(redact_getnet(payload))
        for secret in ("abcdef1234", "987", "JOAO", "12345678909", "0002010102"):
            self.assertNotIn(secret, text)
        self.assertEqual(redact_getnet([{"amount": 1}, "x"]), [{"amount": 1}, "x"])


@tagged("post_install", "-at_install")
class TestGetnetApi(GetnetBase):
    """The HTTP layer, with `requests` mocked."""

    def setUp(self):
        super().setUp()
        payment_provider._ACCESS_TOKENS.clear()
        self.addCleanup(payment_provider._ACCESS_TOKENS.clear)

    def _token_response(self, **values):
        return fake_http_response(
            200, {"access_token": "token-1", "expires_in": 3600, **values}
        )

    def test_access_token_is_cached(self):
        with patch(REQUESTS, return_value=self._token_response()) as request:
            self.assertEqual(self.getnet._getnet_get_access_token(), "token-1")
            self.assertEqual(self.getnet._getnet_get_access_token(), "token-1")
            self.assertEqual(request.call_count, 1)
            self.getnet._getnet_get_access_token(force=True)
            self.assertEqual(request.call_count, 2)
        args, kwargs = request.call_args
        self.assertEqual(
            args[1], "https://api-homologacao.getnet.com.br/auth/oauth/v2/token"
        )
        self.assertEqual(kwargs["auth"], ("client-1", "secret-1"))
        self.assertEqual(kwargs["data"]["grant_type"], "client_credentials")
        self.assertEqual(kwargs["headers"]["seller_id"], "seller-1")

    @mute_logger(MODULE_LOG)
    def test_access_token_refused(self):
        with patch(REQUESTS, return_value=fake_http_response(401, {"error": "x"})):
            with self.assertRaises(GetnetApiError) as error:
                self.getnet._getnet_get_access_token()
        self.assertEqual(error.exception.status_code, 401)

    @mute_logger(MODULE_LOG)
    def test_access_token_unreachable(self):
        with patch(REQUESTS, side_effect=requests.exceptions.ConnectionError()):
            with self.assertRaises(GetnetApiError):
                self.getnet._getnet_get_access_token()
        with patch(REQUESTS, return_value=fake_http_response(200, None)):
            with self.assertRaises(GetnetApiError):
                self.getnet._getnet_get_access_token()

    def _request(self, *responses, **kwargs):
        """Run `_getnet_make_request` with the token fetched by `requests` too."""
        side_effect = [self._token_response(), *responses]
        with patch(REQUESTS, side_effect=side_effect) as request:
            result = self.getnet._getnet_make_request("/v1/test", **kwargs)
        return result, request

    def test_request_sends_credentials_and_payload(self):
        result, request = self._request(
            fake_http_response(200, {"ok": True}), payload={"amount": 1}
        )
        self.assertEqual(result, {"ok": True})
        method, url = request.call_args.args
        self.assertEqual(method, "POST")
        self.assertEqual(url, "https://api-homologacao.getnet.com.br/v1/test")
        headers = request.call_args.kwargs["headers"]
        self.assertEqual(headers["Authorization"], "Bearer token-1")
        self.assertEqual(headers["seller_id"], "seller-1")
        self.assertEqual(request.call_args.kwargs["json"], {"amount": 1})

    def test_request_retries_once_after_a_401(self):
        side_effect = [
            self._token_response(),
            fake_http_response(401, {"message": "expired"}),
            self._token_response(access_token="token-2"),
            fake_http_response(200, {"ok": True}),
        ]
        with patch(REQUESTS, side_effect=side_effect) as request:
            result = self.getnet._getnet_make_request("/v1/test", method="GET")
        self.assertEqual(result, {"ok": True})
        self.assertEqual(request.call_count, 4)
        headers = request.call_args.kwargs["headers"]
        self.assertEqual(headers["Authorization"], "Bearer token-2")

    def test_request_keeps_a_second_401_as_an_error(self):
        side_effect = [
            self._token_response(),
            fake_http_response(401, {"message": "no"}),
            self._token_response(),
            fake_http_response(401, {"message": "no"}),
        ]
        with patch(REQUESTS, side_effect=side_effect):
            with self.assertRaises(GetnetApiError) as error:
                self.getnet._getnet_make_request("/v1/test")
        self.assertEqual(error.exception.status_code, 401)

    def test_request_refused_with_details(self):
        body = {
            "message": "Erro",
            "details": [{"description": "Dado invalido", "description_detail": "CVV"}],
        }
        with self.assertRaises(GetnetApiError) as error:
            self._request(fake_http_response(402, body))
        self.assertEqual(error.exception.status_code, 402)
        self.assertEqual(error.exception.payload, body)
        self.assertEqual(error.exception.args[0], "CVV")

    def test_request_refused_without_body(self):
        with self.assertRaises(GetnetApiError) as error:
            self._request(fake_http_response(503, None))
        self.assertIn("503", error.exception.args[0])

    @mute_logger(MODULE_LOG)
    def test_request_unreachable(self):
        side_effect = [self._token_response(), requests.exceptions.Timeout()]
        with patch(REQUESTS, side_effect=side_effect):
            with self.assertRaises(GetnetApiError):
                self.getnet._getnet_make_request("/v1/test")

    def test_request_raw_returns_the_response(self):
        pdf = fake_http_response(200, None, content=b"%PDF-1.4")
        result, _request = self._request(pdf, method="GET", raw=True)
        self.assertIs(result, pdf)

    def test_request_does_not_log_the_card(self):
        payload = {
            "credit": {
                "card": {
                    "number_token": "abcdef1234",
                    "security_code": "987",
                    "cardholder_name": "JOAO DA SILVA",
                }
            }
        }
        with self.assertLogs(MODULE_LOG, "INFO") as logs:
            self._request(fake_http_response(200, {"ok": True}), payload=payload)
        text = "\n".join(logs.output)
        for secret in ("abcdef1234", "987", "JOAO"):
            self.assertNotIn(secret, text)

    def test_tokenize(self):
        with patch(
            f"{PROVIDER_PATH}._getnet_make_request",
            return_value={"number_token": "tok-1"},
        ) as request:
            token = self.getnet._getnet_tokenize("4012001037141112", "7")
        self.assertEqual(token, "tok-1")
        request.assert_called_once_with(
            const.TOKEN_PATH,
            payload={"card_number": "4012001037141112", "customer_id": "7"},
        )
        with patch(f"{PROVIDER_PATH}._getnet_make_request", return_value={}):
            with self.assertRaises(GetnetApiError):
                self.getnet._getnet_tokenize("4012001037141112", "7")

    def test_fetch_payment(self):
        with patch(
            f"{PROVIDER_PATH}._getnet_make_request", return_value={"status": "PAID"}
        ) as request:
            body = self.getnet._getnet_fetch_payment("pay-9")
        self.assertEqual(body, {"status": "PAID"})
        request.assert_called_once_with("/v1/payments/pay-9", method="GET")
