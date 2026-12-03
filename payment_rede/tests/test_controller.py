# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tests.common import JsonRpcException
from odoo.tools import mute_logger

from odoo.addons.payment.tests.http_common import PaymentHttpCommon

from .common import CARD, DOWN, MAKE_REQUEST, RedeCommon, authorization, query
from .test_pix import TID, pix_approved, pix_created

LOGGERS = ("odoo.http", "odoo.addons.payment_rede.controllers.main")


@tagged("post_install", "-at_install")
class TestRedeController(RedeCommon, PaymentHttpCommon):
    def _pay(self, tx, **overrides):
        data = {
            "reference": tx.reference,
            "partner_id": self.partner.id,
            "access_token": self._generate_test_access_token(
                tx.reference, self.partner.id
            ),
            "card": CARD,
            "browser": {},
        }
        data.update(overrides)
        with patch(
            "odoo.addons.payment.utils.generate_access_token",
            new=self._generate_test_access_token,
        ):
            return self.make_jsonrpc_request(
                self._build_url("/payment/rede/payment"), data
            )

    def test_card_payment(self):
        tx = self._create_rede_tx()
        with patch(MAKE_REQUEST, return_value=authorization()):
            result = self._pay(tx)
        self.assertEqual(result, {"redirect_url": False})
        self.env.invalidate_all()
        self.assertEqual(tx.state, "done")

    def test_three_d_secure_redirect(self):
        self.rede.rede_three_d_secure = "optional"
        tx = self._create_rede_tx()
        answer = {
            "returnCode": "220",
            "threeDSecure": {"url": "https://example.com/3ds"},
        }
        with patch(MAKE_REQUEST, return_value=answer) as request:
            result = self._pay(tx, browser={"screenWidth": 1000})
        self.assertEqual(result, {"redirect_url": "https://example.com/3ds"})
        self.assertEqual(
            request.call_args.args[1]["threeDSecure"]["device"]["screenWidth"], 1000
        )

    def test_pix_payment(self):
        tx = self._create_rede_tx(self.pix)
        with patch(MAKE_REQUEST, return_value=pix_created()):
            result = self._pay(tx, card=None)
        self.assertEqual(result, {})
        self.env.invalidate_all()
        self.assertEqual(tx.state, "pending")
        self.assertTrue(tx.pix_copia_cola)

    @mute_logger(*LOGGERS)
    def test_refused_requests(self):
        tx = self._create_rede_tx()
        with patch(MAKE_REQUEST, return_value=authorization()) as request:
            for overrides in (
                {"access_token": "forged"},
                {"reference": "Unknown"},
                {"card": None},
                {"card": {"number": "4"}},
            ):
                with self.assertRaises(JsonRpcException):
                    self._pay(tx, **overrides)
        request.assert_not_called()
        self.env.invalidate_all()
        self.assertEqual(tx.state, "draft")

    def test_success_return_goes_to_the_status_page(self):
        tx = self._create_rede_tx()
        with patch(MAKE_REQUEST, return_value=query(reference=tx.rede_reference)):
            response = self.url_open(
                f"/payment/rede/ok/{tx.rede_reference}", allow_redirects=False
            )
        self.assertEqual(response.status_code, 303)
        self.assertTrue(response.headers["Location"].endswith("/payment/status"))
        self.env.invalidate_all()
        self.assertEqual(tx.state, "done")

    def test_return_of_an_unknown_order(self):
        response = self.url_open("/payment/rede/ok/NOPE", allow_redirects=False)
        self.assertEqual(response.status_code, 303)

    def test_failure_return(self):
        tx = self._create_rede_tx()
        tx._set_pending()
        with patch(MAKE_REQUEST, return_value={"returnCode": "78"}):
            self.url_open(
                f"/payment/rede/fail/{tx.rede_reference}", allow_redirects=False
            )
        self.env.invalidate_all()
        self.assertEqual(tx.state, "error")
        self.assertIn("authentication", tx.state_message)

    def test_failure_return_of_a_payment_rede_approved_anyway(self):
        tx = self._create_rede_tx()
        tx._set_pending()
        with patch(MAKE_REQUEST, return_value=query(reference=tx.rede_reference)):
            self.url_open(
                f"/payment/rede/fail/{tx.rede_reference}", allow_redirects=False
            )
        self.env.invalidate_all()
        self.assertEqual(tx.state, "done")
        self.url_open("/payment/rede/fail/NOPE", allow_redirects=False)

    def test_callback(self):
        tx = self._create_rede_tx()
        tx._set_pending()
        with patch(MAKE_REQUEST, return_value=query(reference=tx.rede_reference)):
            response = self.url_open(
                f"/payment/rede/cb/{tx.rede_reference}", data={"returnCode": "00"}
            )
        self.assertEqual(response.status_code, 200)
        self.env.invalidate_all()
        self.assertEqual(tx.state, "done")
        self.assertEqual(
            self.url_open("/payment/rede/cb/NOPE", data={"a": "b"}).status_code, 200
        )

    @mute_logger(*LOGGERS)
    def test_return_when_rede_is_down(self):
        tx = self._create_rede_tx()
        tx._set_pending()
        with patch(MAKE_REQUEST, side_effect=ValidationError(DOWN)):
            response = self.url_open(
                f"/payment/rede/ok/{tx.rede_reference}", allow_redirects=False
            )
        self.assertEqual(response.status_code, 303)
        self.env.invalidate_all()
        self.assertEqual(tx.state, "pending")


@tagged("post_install", "-at_install")
class TestRedeWebhook(RedeCommon, PaymentHttpCommon):
    def _post(self, payload, **kwargs):
        headers = {"Content-Type": "application/json", **kwargs.pop("headers", {})}
        return self.url_open(
            "/payment/rede/webhook",
            data=json.dumps(payload).encode(),
            headers=headers,
            **kwargs,
        )

    def _pix(self):
        tx = self._create_rede_tx(self.pix)
        with patch(MAKE_REQUEST, return_value=pix_created()):
            tx._rede_send_pix()
        return tx

    def _event(self, tid=TID, event="PV.UPDATE_TRANSACTION_PIX"):
        return {
            "id": "f526fd25-da12-4874-a24d-c926186301e9",
            "merchantId": "90104480",
            "events": [event],
            "data": {"txid": "RERO8044", "id": tid, "endToEndId": "E0000"},
        }

    def test_pix_paid(self):
        tx = self._pix()
        with patch(MAKE_REQUEST, return_value=pix_approved()) as request:
            response = self._post(self._event())
        self.assertEqual(response.status_code, 200)
        self.assertEqual(request.call_args.args[0], f"transactions/{TID}")
        self.env.invalidate_all()
        self.assertEqual(tx.state, "done")

    def test_repeated_notification_is_harmless(self):
        tx = self._pix()
        with patch(MAKE_REQUEST, return_value=pix_approved()):
            self._post(self._event())
            self._post(self._event())
        self.env.invalidate_all()
        self.assertEqual(tx.state, "done")
        self.assertEqual(
            self.env["payment.transaction"].search_count(
                [("provider_reference", "=", TID)]
            ),
            1,
        )

    def test_unknown_transaction_and_other_events(self):
        with patch(MAKE_REQUEST) as request:
            self.assertEqual(self._post(self._event(tid="999")).status_code, 200)
            self.assertEqual(
                self._post(self._event(event="PV.REFUND_PIX")).status_code, 200
            )
            self.assertEqual(self._post({"events": []}).status_code, 200)
        request.assert_not_called()

    @mute_logger(*LOGGERS)
    def test_body_that_is_not_json(self):
        response = self.url_open(
            "/payment/rede/webhook",
            data=b"not json",
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 400)

    @mute_logger(*LOGGERS)
    def test_token(self):
        self.rede.rede_webhook_token = "s3cret"
        tx = self._pix()
        with patch(MAKE_REQUEST, return_value=pix_approved()):
            self.assertEqual(self._post(self._event()).status_code, 403)
            self.assertEqual(
                self._post(
                    self._event(), headers={"Authorization": "wrong"}
                ).status_code,
                403,
            )
            self.env.invalidate_all()
            self.assertEqual(tx.state, "pending")
            self.assertEqual(
                self._post(
                    self._event(), headers={"Authorization": "s3cret"}
                ).status_code,
                200,
            )
        self.env.invalidate_all()
        self.assertEqual(tx.state, "done")
