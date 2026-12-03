# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
from unittest.mock import MagicMock, patch

import requests

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import PagarmeCommon


def _response(status=200, payload=None, content_type="application/json", content=None):
    response = MagicMock()
    response.ok = status < 400
    response.status_code = status
    body = json.dumps(payload).encode() if payload is not None else b""
    response.content = content if content is not None else body
    response.json.side_effect = lambda: json.loads(response.content)
    response.headers = {"Content-Type": content_type}
    return response


@tagged("post_install", "-at_install")
class TestProvider(PagarmeCommon):
    def test_features(self):
        self.assertTrue(self.provider.support_installments)
        self.assertEqual(self.provider.support_refund, "partial")
        self.assertEqual(self.provider.support_manual_capture, "full_only")

    def test_only_reais(self):
        self.assertEqual(
            self.provider._get_supported_currencies().mapped("name"), ["BRL"]
        )

    def test_default_methods(self):
        codes = self.provider._get_default_payment_method_codes()
        self.assertTrue({"card", "pix", "boleto", "elo"} <= codes)
        other = self.env["payment.provider"].search([("code", "=", "none")], limit=1)
        self.assertFalse(other._get_default_payment_method_codes())

    def test_data_provider(self):
        data = self.env.ref("payment_pagarme.payment_provider_pagarme")
        self.assertEqual(data.code, "pagarme")
        self.assertEqual(
            set(data.payment_method_ids.mapped("code")),
            {"card", "visa", "mastercard", "elo", "amex", "hipercard", "pix", "boleto"},
        )
        self.assertTrue(data.image_128)

    def test_inline_form_values_have_no_secret(self):
        values = self.provider._pagarme_get_inline_form_values()
        self.assertEqual(values["public_key"], "pk_test_123")
        self.assertNotIn("sk_test_123", json.dumps(values))
        self.assertIn("/test/", values["tds_library_url"])
        self.provider.state = "enabled"
        self.assertIn(
            "/live/", self.provider._pagarme_get_inline_form_values()["tds_library_url"]
        )
        self.assertEqual(self.provider._pagarme_get_environment(), "live")

    def test_inline_form_renders_card_form_only_for_card(self):
        values = {"provider_sudo": self.provider, "pm_sudo": self.methods["card"]}
        html = str(self.env["ir.qweb"]._render("payment_pagarme.inline_form", values))
        self.assertIn("o_pagarme_inline_form", html)
        self.assertIn("pk_test_123", html)
        self.assertIn("card_number", html)
        values["pm_sudo"] = self.methods["pix"]
        html = str(self.env["ir.qweb"]._render("payment_pagarme.inline_form", values))
        self.assertNotIn("o_pagarme_inline_form", html)

    def test_request_sends_the_secret_key_and_hides_data(self):
        with patch(
            "odoo.addons.payment_pagarme.models.payment_provider.requests.request",
            return_value=_response(200, {"id": "or_1"}),
        ) as request:
            data = self.provider._pagarme_make_request(
                "orders", {"customer": {"document": "123"}}
            )
        self.assertEqual(data, {"id": "or_1"})
        args, kwargs = request.call_args
        self.assertEqual(args[0], "POST")
        self.assertEqual(args[1], "https://api.pagar.me/core/v5/orders")
        self.assertEqual(kwargs["auth"], ("sk_test_123", ""))

    def test_request_error_message(self):
        answer = _response(
            422,
            {
                "message": "The request is invalid.",
                "errors": {"order.customer.document": ["Invalid document"]},
            },
        )
        with (
            patch(
                "odoo.addons.payment_pagarme.models.payment_provider.requests.request",
                return_value=answer,
            ),
            self.assertRaisesRegex(ValidationError, "Invalid document"),
        ):
            self.provider._pagarme_make_request("orders", {})

    def test_request_without_body_or_json(self):
        with (
            patch(
                "odoo.addons.payment_pagarme.models.payment_provider.requests.request",
                return_value=_response(500, content=b"<html>"),
            ),
            self.assertRaisesRegex(ValidationError, "HTTP 500"),
        ):
            self.provider._pagarme_make_request("orders", {})
        self.assertEqual(self.provider._pagarme_get_error_message(None), "")

    @mute_logger("odoo.addons.payment_pagarme.models.payment_provider")
    def test_request_connection_error(self):
        with (
            patch(
                "odoo.addons.payment_pagarme.models.payment_provider.requests.request",
                side_effect=requests.exceptions.ConnectionError,
            ),
            self.assertRaisesRegex(ValidationError, "connection"),
        ):
            self.provider._pagarme_make_request("orders", {})

    def test_fetch_pdf(self):
        path = "odoo.addons.payment_pagarme.models.payment_provider.requests.get"
        with patch(
            path,
            return_value=_response(
                200, content=b"%PDF", content_type="application/pdf"
            ),
        ):
            self.assertEqual(self.provider._pagarme_fetch_pdf("https://x"), b"%PDF")
        with patch(path, return_value=_response(200, {}, content_type="text/html")):
            self.assertIsNone(self.provider._pagarme_fetch_pdf("https://x"))
        with patch(path, side_effect=requests.exceptions.Timeout):
            self.assertIsNone(self.provider._pagarme_fetch_pdf("https://x"))
