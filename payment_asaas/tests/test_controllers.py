# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json

from odoo.tests import JsonRpcException, tagged
from odoo.tools import mute_logger

from odoo.addons.payment.tests.http_common import PaymentHttpCommon

from .common import CARD, DEVICE, AsaasCommon, payment_data


@tagged("post_install", "-at_install")
class TestControllers(AsaasCommon, PaymentHttpCommon):
    def _pay_params(self, tx, **extra):
        cents = 120000
        return {
            "reference": tx.reference,
            "converted_amount": cents,
            "currency_id": self.currency.id,
            "partner_id": self.partner.id,
            "access_token": self._generate_test_access_token(
                tx.reference, cents, self.currency.id, self.partner.id
            ),
            "card": CARD,
            "device_info": DEVICE,
            **extra,
        }

    def _webhook(self, event, token="webhook-secret", **payment):
        headers = {"Content-Type": "application/json"}
        if token:
            headers["asaas-access-token"] = token
        body = {"id": "evt_1", "event": event, "payment": payment_data(**payment)}
        return self.opener.post(
            self._build_url("/payment/asaas/webhook"),
            data=json.dumps(body),
            headers=headers,
        )

    # === card form === #

    def test_card_form_is_rendered(self):
        response = self._portal_pay(
            **self._prepare_pay_values(
                amount=self.amount, currency=self.currency, partner=self.partner
            )
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn(f"o_card_number_{self.provider.id}", response.text)

    # === pay route === #

    def test_pay_route_charges_the_card(self):
        tx = self._create_transaction("direct")
        self._api_for_payment()
        result = self.make_jsonrpc_request(
            self._build_url("/payment/asaas/pay"), self._pay_params(tx)
        )
        self.assertEqual(result, {"challenge_url": None, "error": None})
        self.assertEqual(tx.state, "done")

    def test_pay_route_returns_the_challenge(self):
        tx = self._create_transaction("direct")
        url = "https://bank.example/challenge"
        self._api_for_payment(
            payment_data(status="PENDING", threeDSecureChallengeUrl=url)
        )
        result = self.make_jsonrpc_request(
            self._build_url("/payment/asaas/pay"), self._pay_params(tx)
        )
        self.assertEqual(result["challenge_url"], url)
        self.assertEqual(tx.state, "pending")

    @mute_logger("odoo.http")
    def test_pay_route_refuses_tampered_values(self):
        tx = self._create_transaction("direct")
        self._api_for_payment()
        url = self._build_url("/payment/asaas/pay")
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request(
                url, self._pay_params(tx, access_token="not-the-token")
            )
        cents = 100
        params = self._pay_params(
            tx,
            converted_amount=cents,
            access_token=self._generate_test_access_token(
                tx.reference, cents, self.currency.id, self.partner.id
            ),
        )
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request(url, params)
        self.assertEqual(tx.state, "draft")

    @mute_logger("odoo.http")
    def test_pay_route_refuses_an_unknown_transaction(self):
        tx = self._create_transaction("direct")
        params = self._pay_params(tx, reference="unknown")
        params["access_token"] = self._generate_test_access_token(
            "unknown", 120000, self.currency.id, self.partner.id
        )
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request(self._build_url("/payment/asaas/pay"), params)

    # === return route === #

    def test_return_from_the_challenge_fetches_the_payment(self):
        tx = self._create_transaction("direct")
        tx.write({"provider_reference": "pay_1", "state": "pending"})
        calls = self._mock_api({("GET", "/payments/pay_1"): payment_data()})
        response = self.opener.get(
            self._build_url("/payment/asaas/return/ASAAS-TEST-1"),
            allow_redirects=False,
        )
        self.assertIn(response.status_code, (302, 303))
        self.assertTrue(response.headers["Location"].endswith("/payment/status"))
        self.assertEqual(calls[0][:2], ("GET", "/payments/pay_1"))
        self.assertEqual(tx.state, "done")

    @mute_logger("odoo.addons.payment_asaas.controllers.main")
    def test_return_survives_an_error_of_the_api(self):
        from odoo.exceptions import ValidationError

        tx = self._create_transaction("direct")
        tx.write({"provider_reference": "pay_1", "state": "pending"})
        self._mock_api({("GET", "/payments/pay_1"): ValidationError("Asaas: down")})
        response = self.opener.get(
            self._build_url("/payment/asaas/return/ASAAS-TEST-1"),
            allow_redirects=False,
        )
        self.assertIn(response.status_code, (302, 303))
        self.assertEqual(tx.state, "pending")

    def test_return_without_a_payment_just_redirects(self):
        response = self.opener.get(
            self._build_url("/payment/asaas/return/unknown"), allow_redirects=False
        )
        self.assertIn(response.status_code, (302, 303))

    # === webhook === #

    def test_webhook_confirms_the_payment(self):
        tx = self._create_transaction("direct")
        tx.write({"provider_reference": "pay_1", "state": "pending"})
        response = self._webhook("PAYMENT_CONFIRMED")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(tx.state, "done")

    def test_webhook_is_idempotent(self):
        tx = self._create_transaction("direct")
        self.assertEqual(self._webhook("PAYMENT_CONFIRMED").status_code, 200)
        self.assertEqual(self._webhook("PAYMENT_CONFIRMED").status_code, 200)
        self.assertEqual(tx.state, "done")

    @mute_logger("odoo.addons.payment_asaas.controllers.main")
    def test_webhook_refuses_a_wrong_or_missing_token(self):
        tx = self._create_transaction("direct")
        self.assertEqual(
            self._webhook("PAYMENT_CONFIRMED", token="wrong").status_code, 403
        )
        self.assertEqual(
            self._webhook("PAYMENT_CONFIRMED", token=None).status_code, 403
        )
        self.assertEqual(tx.state, "draft")

    @mute_logger("odoo.addons.payment_asaas.controllers.main")
    def test_webhook_refuses_a_disabled_provider(self):
        self.provider.state = "disabled"
        self.assertEqual(self._webhook("PAYMENT_CONFIRMED").status_code, 403)

    @mute_logger("odoo.addons.payment_asaas.controllers.main")
    def test_webhook_acknowledges_an_unknown_payment(self):
        response = self._webhook(
            "PAYMENT_CONFIRMED", id="pay_404", externalReference="x"
        )
        self.assertEqual(response.status_code, 200)

    def test_webhook_records_a_refund(self):
        tx = self._create_transaction("direct")
        tx.write({"provider_reference": "pay_1", "state": "done"})
        self.assertEqual(
            self._webhook("PAYMENT_REFUNDED", status="REFUNDED").status_code, 200
        )
        self.assertEqual(tx.child_transaction_ids.amount, -1200.0)
