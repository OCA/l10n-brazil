# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import Mock, patch

import requests
from psycopg2 import IntegrityError

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from ..models.payment_provider import rede_redact
from .common import RedeCommon

REQUESTS = "odoo.addons.payment_rede.models.payment_provider.requests"


def http_response(content, status=200):
    response = Mock()
    response.status_code = status
    response.ok = status < 400
    response.content = b"x" if content is not None else b""
    if isinstance(content, Exception):
        response.json.side_effect = content
    else:
        response.json.return_value = content
    return response


TOKEN = http_response({"access_token": "tok-1", "expires_in": 1440})


@tagged("post_install", "-at_install")
class TestRedeProvider(RedeCommon):
    def test_features(self):
        self.assertTrue(self.rede.support_installments)
        self.assertEqual(self.rede.support_manual_capture, "full_only")
        self.assertEqual(self.rede.support_refund, "partial")
        self.assertFalse(self.dummy_provider.support_installments)
        self.assertEqual(self.rede._get_supported_currencies().mapped("name"), ["BRL"])
        self.assertIn("pix", self.rede._get_default_payment_method_codes())
        self.assertTrue(self.rede._should_build_inline_form())
        self.assertFalse(self.rede._should_build_inline_form(is_validation=True))
        self.assertEqual(self.rede._rede_environment(), "test")
        self.assertEqual(
            self.rede.rede_webhook_url,
            self.rede.get_base_url() + "/payment/rede/webhook",
        )

    def test_reference_prefix_takes_letters_and_digits(self):
        with self.assertRaises(ValidationError):
            self.rede.rede_reference_prefix = "AB-1"
        self.rede.rede_reference_prefix = "AB1"

    @mute_logger("odoo.sql_db")
    def test_pix_validity_range(self):
        with self.assertRaises(IntegrityError), self.cr.savepoint():
            self.rede.rede_pix_expiration_minutes = 0

    def test_token_is_asked_once_and_sent_as_bearer(self):
        with (
            patch(f"{REQUESTS}.post", return_value=TOKEN) as post,
            patch(
                f"{REQUESTS}.request", return_value=http_response({"returnCode": "00"})
            ) as request,
        ):
            self.rede._rede_make_request("transactions", {"a": 1})
            self.rede._rede_make_request("transactions/1", method="GET")
        self.assertEqual(post.call_count, 1)
        self.assertIn("rl7-sandbox-api", post.call_args.args[0])
        self.assertTrue(
            post.call_args.kwargs["headers"]["Authorization"].startswith("Basic ")
        )
        self.assertEqual(
            request.call_args.kwargs["headers"]["Authorization"], "Bearer tok-1"
        )
        self.assertIn("sandbox-erede", request.call_args.args[1])
        self.assertTrue(request.call_args.args[1].endswith("/v2/transactions/1"))

    def test_production_urls(self):
        self.rede.state = "enabled"
        with (
            patch(f"{REQUESTS}.post", return_value=TOKEN) as post,
            patch(
                f"{REQUESTS}.request", return_value=http_response({"returnCode": "00"})
            ) as request,
        ):
            self.rede._rede_make_request("transactions", {})
        self.assertEqual(
            post.call_args.args[0], "https://api.userede.com.br/redelabs/oauth2/token"
        )
        self.assertEqual(
            request.call_args.args[1],
            "https://api.userede.com.br/erede/v2/transactions",
        )

    def test_expired_token_is_renewed_once(self):
        new_token = http_response({"access_token": "tok-2"})
        with (
            patch(f"{REQUESTS}.post", side_effect=[TOKEN, new_token]) as post,
            patch(
                f"{REQUESTS}.request",
                side_effect=[
                    http_response({}, 401),
                    http_response({"returnCode": "00"}),
                ],
            ) as request,
        ):
            result = self.rede._rede_make_request("transactions", {})
        self.assertEqual(result, {"returnCode": "00"})
        self.assertEqual(post.call_count, 2)
        self.assertEqual(
            request.call_args.kwargs["headers"]["Authorization"], "Bearer tok-2"
        )

    def test_business_error_returns_the_body(self):
        body = {"returnCode": "51", "returnMessage": "Denied"}
        with (
            patch(f"{REQUESTS}.post", return_value=TOKEN),
            patch(f"{REQUESTS}.request", return_value=http_response(body, 422)),
        ):
            self.assertEqual(self.rede._rede_make_request("transactions", {}), body)

    @mute_logger("odoo.addons.payment_rede.models.payment_provider")
    def test_failures_raise(self):
        with (
            patch(f"{REQUESTS}.post", return_value=TOKEN),
            patch(f"{REQUESTS}.request", return_value=http_response({}, 500)),
            self.assertRaises(ValidationError),
        ):
            self.rede._rede_make_request("transactions", {})
        with (
            patch(f"{REQUESTS}.post", return_value=TOKEN),
            patch(f"{REQUESTS}.request", return_value=http_response(ValueError(), 502)),
            self.assertRaises(ValidationError),
        ):
            self.rede._rede_make_request("transactions", {})
        with (
            patch(f"{REQUESTS}.post", return_value=TOKEN),
            patch(
                f"{REQUESTS}.request", side_effect=requests.exceptions.Timeout("slow")
            ),
            self.assertRaises(ValidationError),
        ):
            self.rede._rede_make_request("transactions", {})

    @mute_logger("odoo.addons.payment_rede.models.payment_provider")
    def test_token_failures_raise(self):
        with (
            patch(f"{REQUESTS}.post", return_value=http_response({}, 401)),
            self.assertRaises(ValidationError),
        ):
            self.rede._rede_get_access_token()
        with (
            patch(
                f"{REQUESTS}.post", side_effect=requests.exceptions.ConnectionError("x")
            ),
            self.assertRaises(ValidationError),
        ):
            self.rede._rede_get_access_token()

    def test_card_never_reaches_the_log(self):
        payload = {
            "cardNumber": "5448280000000007",
            "securityCode": "235",
            "cardholderName": "JOAO DA SILVA",
            "expirationMonth": 12,
            "threeDSecure": {"billing": {"emailAddress": "joao@example.com"}},
        }
        with (
            patch(f"{REQUESTS}.post", return_value=TOKEN),
            patch(
                f"{REQUESTS}.request", return_value=http_response({"returnCode": "00"})
            ),
            self.assertLogs("odoo.addons.payment_rede.models.payment_provider") as logs,
        ):
            self.rede._rede_make_request("transactions", payload)
        text = "\n".join(logs.output)
        for secret in ("5448280000000007", "235", "JOAO", "joao@example.com", "tok-1"):
            self.assertNotIn(secret, text)
        self.assertIn("***0007", text)
        self.assertEqual(payload["cardNumber"], "5448280000000007")

    def test_redact_hides_pix_and_list_items(self):
        data = rede_redact(
            {
                "qrCodeResponse": {"qrCodeData": "0002", "qrCodeImage": "iVBOR"},
                "items": [{"ipAddress": "1.2.3.4"}],
            }
        )
        self.assertEqual(data["qrCodeResponse"]["qrCodeData"], "***")
        self.assertEqual(data["items"][0]["ipAddress"], "***")

    def test_inline_form(self):
        render = self.env["ir.qweb"]._render
        card_form = str(
            render(
                "payment_rede.inline_form",
                {"provider_sudo": self.rede, "pm_sudo": self.card},
            )
        )
        self.assertIn("card_number", card_form)
        pix_form = str(
            render(
                "payment_rede.inline_form",
                {"provider_sudo": self.rede, "pm_sudo": self.pix},
            )
        )
        self.assertNotIn("card_number", pix_form)
        self.assertIn("QR code", pix_form)
