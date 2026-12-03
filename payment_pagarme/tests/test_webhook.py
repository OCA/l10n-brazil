# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json

from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.payment.tests.http_common import PaymentHttpCommon

from ..controllers.main import PagarmeController
from .common import PagarmeCommon, card_charge, order


@tagged("post_install", "-at_install")
class TestWebhook(PagarmeCommon, PaymentHttpCommon):
    def _post(self, event):
        return self.opener.post(
            self._build_url("/payment/pagarme/webhook"),
            data=event if isinstance(event, str) else json.dumps(event),
            headers={"Content-Type": "application/json"},
        )

    def _pending_tx(self):
        tx = self._tx("card")
        charge = card_charge(100000, status="pending", last_status="x")
        with self._mock(order(charge)):
            tx._pagarme_create_order("token_abc")
        self.assertEqual(tx.state, "pending")
        return tx

    def test_order_paid(self):
        tx = self._pending_tx()
        event = {"id": "hook_1", "type": "order.paid", "data": {"id": "or_1"}}
        with self._mock(order(card_charge(100000))) as request:
            response = self._post(event)
            self._post(event)  # Pagar.me retries: nothing else changes.
        self.assertEqual(response.status_code, 200)
        self.assertEqual(request.call_args[0][0], "orders/or_1")
        self.assertEqual(tx.state, "done")

    def test_charge_event_names_the_order(self):
        tx = self._pending_tx()
        event = {
            "type": "charge.paid",
            "data": {"id": "ch_card1", "order": {"id": "or_1"}},
        }
        with self._mock(order(card_charge(100000))):
            self._post(event)
        self.assertEqual(tx.state, "done")

    def test_chargeback_event(self):
        tx = self._pending_tx()
        event = {
            "type": "chargeback.received",
            "data": {"charge": {"order": {"id": "or_1"}}},
        }
        with self._mock(order(card_charge(100000, status="chargedback"))):
            self._post(event)
        self.assertEqual(tx.state, "error")

    def test_order_id_of_the_event(self):
        order_id = PagarmeController._get_order_id
        self.assertEqual(order_id({"type": "x", "data": {"order_id": "or_2"}}), "or_2")
        self.assertEqual(order_id({"type": "x", "data": {"id": "or_3"}}), "or_3")
        self.assertIsNone(order_id({"type": "x", "data": {"id": "ch_1"}}))
        self.assertIsNone(order_id({"type": "x", "data": "text"}))

    def test_failed_payment_event(self):
        tx = self._pending_tx()
        event = {"type": "charge.payment_failed", "data": {"order": {"id": "or_1"}}}
        failed = card_charge(100000, status="failed", last_status="not_authorized")
        with self._mock(order(failed)):
            self._post(event)
        self.assertEqual(tx.state, "error")

    def test_the_body_alone_changes_nothing(self):
        tx = self._pending_tx()
        event = {"type": "order.paid", "data": {"id": "or_1", "status": "paid"}}
        with self._mock(order(card_charge(100000, status="pending", last_status="x"))):
            self._post(event)
        self.assertEqual(tx.state, "pending")

    def test_ignored_events(self):
        tx = self._pending_tx()
        with self._mock(order(card_charge(100000))) as request:
            self.assertEqual(
                self._post({"type": "customer.created", "data": {}}).status_code, 200
            )
            self.assertEqual(
                self._post({"type": "order.paid", "data": {}}).status_code, 200
            )
            self.assertEqual(
                self._post(
                    {"type": "order.paid", "data": {"id": "or_unknown"}}
                ).status_code,
                200,
            )
        request.assert_not_called()
        self.assertEqual(tx.state, "pending")

    @mute_logger("odoo.http")
    def test_invalid_body(self):
        self.assertEqual(self._post("not json").status_code, 403)
        self.assertEqual(self._post("[1, 2]").status_code, 403)

    @mute_logger("odoo.addons.payment_pagarme.controllers.main")
    def test_processing_error_asks_for_a_retry(self):
        self._pending_tx()
        broken = {"id": "or_1", "status": "pending", "charges": []}
        with self._mock(broken):
            response = self._post({"type": "order.paid", "data": {"id": "or_1"}})
        self.assertEqual(response.status_code, 500)
