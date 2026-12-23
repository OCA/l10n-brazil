# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import hashlib
import json

from odoo.tests import JsonRpcException, tagged
from odoo.tools import mute_logger

from odoo.addons.payment.tests.http_common import PaymentHttpCommon

from .common import FakeResponse, PagseguroCommon, charge, fake_api, order

HTTP_LOGGER = "odoo.http"
TX_LOGGER = "odoo.addons.payment_pagseguro.models.payment_transaction"
CONTROLLER_LOGGER = "odoo.addons.payment_pagseguro.controllers.main"
PROVIDER_LOGGER = "odoo.addons.payment_pagseguro.models.payment_provider"


@tagged("post_install", "-at_install")
class TestPagseguroController(PagseguroCommon, PaymentHttpCommon):
    def _params(self, tx, **extra):
        params = {
            "reference": tx.reference,
            "partner_id": tx.partner_id.id,
            "access_token": self._generate_test_access_token(
                tx.reference, tx.partner_id.id
            ),
        }
        params.update(extra)
        return params

    def _pay(self, tx, **extra):
        return self.make_jsonrpc_request(
            self._build_url("/payment/pagseguro/payment"), self._params(tx, **extra)
        )

    def test_payment_route_charges_the_card(self):
        tx = self._tx()
        with fake_api(order("TX-1", charge("TX-1"))) as api:
            self._pay(tx, encrypted_card="ENC", card_holder="M SOUZA")
        method = api.calls[0]["json"]["charges"][0]["payment_method"]
        self.assertEqual(method["card"]["encrypted"], "ENC")
        self.assertEqual(tx.state, "done")

    @mute_logger(HTTP_LOGGER)
    def test_payment_route_refuses_tampered_data(self):
        tx = self._tx()
        params = self._params(tx, encrypted_card="ENC")
        params["access_token"] = "wrong"
        with fake_api() as api:
            with self.assertRaises(JsonRpcException):
                self.make_jsonrpc_request(
                    self._build_url("/payment/pagseguro/payment"), params
                )
        self.assertFalse(api.calls)
        self.assertEqual(tx.state, "draft")

    @mute_logger(HTTP_LOGGER)
    def test_payment_route_refuses_unknown_and_processed_transactions(self):
        tx = self._tx()
        params = self._params(tx, encrypted_card="ENC")
        params["reference"] = "UNKNOWN"
        params["access_token"] = self._generate_test_access_token(
            "UNKNOWN", tx.partner_id.id
        )
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request(
                self._build_url("/payment/pagseguro/payment"), params
            )
        tx._set_pending()
        with fake_api() as api:
            with self.assertRaises(JsonRpcException):
                self._pay(tx, encrypted_card="ENC")
        self.assertFalse(api.calls)

    def _webhook(self, data, token="TOKEN", signature=None, raw=None):
        raw = raw if raw is not None else json.dumps(data, separators=(",", ":"))
        if signature is None:
            signature = hashlib.sha256(f"{token}-{raw}".encode()).hexdigest()
        return self.url_open(
            "/payment/pagseguro/webhook",
            data=raw,
            headers={
                "Content-Type": "application/json",
                "x-authenticity-token": signature,
            },
        )

    def test_webhook_with_a_valid_signature_settles(self):
        tx = self._tx(self.pix)
        tx._set_pending()
        data = order("TX-1", charge("TX-1", method="PIX"))
        response = self._webhook(data)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(tx.state, "done")
        # PagBank repeats notifications: the second one changes nothing.
        self.assertEqual(self._webhook(data).status_code, 200)
        self.assertEqual(tx.state, "done")

    def test_webhook_with_an_invalid_signature(self):
        tx = self._tx(self.pix)
        tx._set_pending()
        data = order("TX-1", charge("TX-1", method="PIX"))
        for response in (
            self._webhook(data, token="OTHER"),
            self._webhook(data, signature="0" * 64),
        ):
            self.assertEqual(response.status_code, 403)
        self.assertEqual(tx.state, "pending")

    def test_webhook_without_signature_header(self):
        tx = self._tx(self.pix)
        tx._set_pending()
        data = json.dumps(order("TX-1", charge("TX-1", method="PIX")))
        response = self.url_open(
            "/payment/pagseguro/webhook",
            data=data,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(tx.state, "pending")

    def test_webhook_unreadable_and_unknown(self):
        self.assertEqual(self._webhook({}, raw="not json").status_code, 400)
        data = order("NOPE", charge("NOPE"))
        self.assertEqual(self._webhook(data).status_code, 200)

    @mute_logger(CONTROLLER_LOGGER, TX_LOGGER, PROVIDER_LOGGER)
    def test_webhook_that_cannot_be_handled_is_acknowledged(self):
        tx = self._tx(self.pix)
        tx._set_pending()
        tx.provider_reference = "CHAR_1"
        with fake_api(FakeResponse({}, status=500)):
            response = self._webhook({"id": "CHAR_1"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(tx.state, "pending")
