# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
from unittest.mock import patch

from odoo.tests import JsonRpcException, tagged
from odoo.tools import mute_logger

from odoo.addons.payment.tests.http_common import PaymentHttpCommon

from .. import const
from ..utils import GetnetApiError
from .common import (
    ACCESS_TOKEN,
    CARD,
    GetnetCommon,
    credit_response,
    fake_http_response,
)

PAYMENT = "/payment/getnet/payment"
WEBHOOK = "/payment/getnet/webhook"
CHALLENGE = "/v1/payments/credit/3ds/abc"


@tagged("post_install", "-at_install")
class TestGetnetPaymentRoute(GetnetCommon, PaymentHttpCommon):
    def _sealed_values(self, tx):
        # Outside of a request the token is made with the test environment.
        with patch(ACCESS_TOKEN, side_effect=self._generate_test_access_token):
            return tx._get_specific_processing_values(
                {"reference": tx.reference, "partner_id": tx.partner_id.id}
            )

    def _params(self, tx, **values):
        sealed = self._sealed_values(tx)
        params = {
            "reference": tx.reference,
            "converted_amount": sealed["converted_amount"],
            "currency_id": tx.currency_id.id,
            "partner_id": tx.partner_id.id,
            "access_token": sealed["access_token"],
        }
        params.update(values)
        return params

    def test_card_payment(self):
        tx = self._create_transaction("direct")
        result = self.make_jsonrpc_request(PAYMENT, self._params(tx, card=CARD))
        self.assertEqual(result, {})
        self.assertEqual(tx.state, "done")

    def test_pix_payment(self):
        tx = self._create_transaction("direct", payment_method_id=self.pix_method.id)
        result = self.make_jsonrpc_request(PAYMENT, self._params(tx))
        self.assertEqual(result, {})
        self.assertEqual(tx.state, "pending")
        self.assertTrue(tx.pix_copia_cola)

    @mute_logger("odoo.http")
    def test_tampered_request_is_refused(self):
        tx = self._create_transaction("direct")
        params = self._params(tx, card=CARD, access_token="forged")
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request(PAYMENT, params)
        self.assertEqual(tx.state, "draft")
        self.assertFalse(self.calls)

    @mute_logger("odoo.http")
    def test_amount_other_than_the_transaction_is_refused(self):
        tx = self._create_transaction("direct")
        token = self._generate_test_access_token(
            tx.reference, 1, tx.currency_id.id, tx.partner_id.id
        )
        params = self._params(tx, card=CARD, converted_amount=1, access_token=token)
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request(PAYMENT, params)
        self.assertEqual(tx.state, "draft")

    @mute_logger("odoo.http")
    def test_unknown_transaction_is_refused(self):
        tx = self._create_transaction("direct")
        token = self._generate_test_access_token(
            "nothing", 100000, tx.currency_id.id, tx.partner_id.id
        )
        params = self._params(tx, card=CARD, reference="nothing", access_token=token)
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request(PAYMENT, params)
        self.assertEqual(tx.state, "draft")

    def _challenge_url(self):
        self.responses[const.CREDIT_PATH] = credit_response(
            status="PENDING",
            additional_data={"_links": [{"rel": "3ds_html", "href": CHALLENGE}]},
        )
        tx = self._create_transaction("direct")
        result = self.make_jsonrpc_request(PAYMENT, self._params(tx, card=CARD))
        return tx, result["challenge_url"]

    def test_payment_with_challenge(self):
        tx, url = self._challenge_url()
        self.assertEqual(tx.state, "pending")
        self.assertTrue(url.startswith("/payment/getnet/3ds/challenge?reference="))
        self.responses[CHALLENGE] = fake_http_response(
            content=b"<html>challenge</html>"
        )
        response = self.url_open(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b"<html>challenge</html>")
        self.assertIn("sandbox", response.headers["Content-Security-Policy"])
        self.assertEqual(
            self._calls_to(CHALLENGE)[0]["headers"], {"Accept": "text/html"}
        )

    def test_challenge_with_an_absolute_link_of_getnet(self):
        tx, url = self._challenge_url()
        tx.getnet_challenge_url = "https://api-homologacao.getnet.com.br" + CHALLENGE
        self.responses[CHALLENGE] = fake_http_response(content=b"<html>ok</html>")
        self.assertEqual(self.url_open(url).status_code, 200)

    def test_challenge_is_not_served_to_anyone(self):
        tx, url = self._challenge_url()
        self.assertEqual(
            self.url_open(url.rsplit("=", 1)[0] + "=forged").status_code, 404
        )
        self.assertEqual(
            self.url_open("/payment/getnet/3ds/challenge").status_code, 404
        )
        # A link outside of Getnet is never fetched.
        tx.getnet_challenge_url = "https://evil.example.com/x"
        self.assertEqual(self.url_open(url).status_code, 404)
        # Neither a transaction without a challenge.
        tx.getnet_challenge_url = False
        self.assertEqual(self.url_open(url).status_code, 404)
        # Nor a challenge Getnet no longer serves.
        tx.getnet_challenge_url = CHALLENGE
        self.responses[CHALLENGE] = GetnetApiError("gone")
        self.assertEqual(self.url_open(url).status_code, 404)


@tagged("post_install", "-at_install")
class TestGetnetWebhook(GetnetCommon, PaymentHttpCommon):
    def setUp(self):
        super().setUp()
        self.tx = self._create_transaction(
            "direct", payment_method_id=self.pix_method.id, provider_reference="pix-1"
        )
        self.tx._set_pending()
        self.notification = {
            "seller_id": "seller-1",
            "payment_id": "pix-1",
            "order_id": self.tx.reference,
            "status": "APPROVED",
            "amount": 100000,
            "payment_type": "pix",
        }

    def _post(self, data=None, raw=None):
        body = raw if raw is not None else json.dumps(data or self.notification)
        return self.url_open(
            WEBHOOK, data=body.encode(), headers={"Content-Type": "application/json"}
        )

    def test_notification_confirms_the_payment(self):
        self.assertEqual(self._post().status_code, 200)
        self.assertEqual(self.tx.state, "done")
        # Repeated, it changes nothing.
        self.assertEqual(self._post().status_code, 200)
        self.assertEqual(self.tx.state, "done")
        self.assertFalse(self.calls)

    def test_notification_in_form_parameters(self):
        data = {**self.notification, "amount": "100000"}
        response = self._make_http_post_request(self._build_url(WEBHOOK), data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.tx.state, "done")

    def test_notification_with_the_id_of_the_payment(self):
        data = dict(self.notification, id="pix-1")
        data.pop("payment_id")
        data.pop("order_id")
        data.pop("amount")
        self.assertEqual(self._post(data).status_code, 200)
        self.assertEqual(self.tx.state, "done")

    def test_denied_notification(self):
        data = dict(self.notification, status="DENIED")
        self.assertEqual(self._post(data).status_code, 200)
        self.assertEqual(self.tx.state, "error")

    def test_other_seller_is_refused(self):
        data = dict(self.notification, seller_id="seller-2")
        self.assertEqual(self._post(data).status_code, 403)
        self.assertEqual(self._post(raw="not json").status_code, 403)
        self.assertEqual(self.tx.state, "pending")

    def test_disabled_provider_is_refused(self):
        self.getnet.state = "disabled"
        self.assertEqual(self._post().status_code, 403)
        self.getnet.state = "test"

    @mute_logger("odoo.addons.payment_getnet.controllers.main")
    def test_what_does_not_match_is_refused(self):
        for change in (
            {"payment_id": "nothing", "order_id": "nothing"},
            {"payment_id": "pix-2"},
            {"amount": 5},
        ):
            self.assertEqual(
                self._post(dict(self.notification, **change)).status_code, 412
            )
        self.assertEqual(self.tx.state, "pending")

    def test_notification_confirmed_with_the_gateway(self):
        self.getnet.getnet_confirm_notifications = True
        self.responses["/v1/payments/pix-1"] = {"status": "PENDING"}
        self.assertEqual(self._post().status_code, 200)
        self.assertEqual(self.tx.state, "pending")
        self.responses["/v1/payments/pix-1"] = {"status": "PAID"}
        self.assertEqual(self._post().status_code, 200)
        self.assertEqual(self.tx.state, "done")

    def test_gateway_that_cannot_confirm_is_asked_to_retry(self):
        self.getnet.getnet_confirm_notifications = True
        self.responses["/v1/payments/pix-1"] = GetnetApiError("down")
        self.assertEqual(self._post().status_code, 503)
        self.assertEqual(self.tx.state, "pending")
