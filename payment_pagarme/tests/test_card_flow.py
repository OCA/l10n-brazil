# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import MagicMock, patch

import requests

from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from odoo.addons.payment.tests.http_common import PaymentHttpCommon

from .common import PagarmeCommon, card_charge, order

TDS_GET = "odoo.addons.payment_pagarme.controllers.main.requests.get"


@tagged("post_install", "-at_install")
class TestCardOrder(PagarmeCommon):
    def test_paid_card_records_the_acquirer_data(self):
        tx = self._tx("card")
        with self._mock(order(card_charge(100000))) as request:
            tx._pagarme_create_order("token_abc")
        payload = request.call_args[0][1]
        self.assertEqual(
            payload["payments"][0]["credit_card"]["card_token"], "token_abc"
        )
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.provider_reference, "ch_card1")
        self.assertEqual(tx.acquirer_reference, "66184")
        self.assertEqual(tx.authorization_code, "890")
        self.assertEqual(tx.card_brand_id.code, "visa")
        self.assertEqual(tx.installments, 1)
        self.assertEqual(tx.amount_charged, 1000.0)

    def test_installments_with_interest_of_the_payer(self):
        tx = self._tx(
            "card",
            installments=6,
            installment_interest_amount=80.0,
            installment_interest_bearer="customer",
        )
        charge = card_charge(108000, installments=6, brand="Mastercard")
        with self._mock(order(charge)):
            tx._pagarme_create_order("token_abc")
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.installments, 6)
        self.assertEqual(tx.amount_charged, 1080.0)
        self.assertEqual(tx.installment_amount, 180.0)
        self.assertEqual(tx.installment_interest_charged_by, "provider")
        self.assertEqual(tx.card_brand_id.code, "mastercard")

    def test_installments_with_interest_of_the_company(self):
        tx = self._tx(
            "card",
            installments=6,
            installment_interest_amount=80.0,
            installment_interest_bearer="company",
        )
        with self._mock(order(card_charge(100000, installments=6))) as request:
            tx._pagarme_create_order("token_abc")
        payment = request.call_args[0][1]["payments"][0]["credit_card"]
        self.assertEqual(payment["installments"], 6)
        self.assertEqual(tx.amount_charged, 1000.0)
        self.assertFalse(tx.installment_interest_charged_by)

    def test_unknown_brand_and_missing_data(self):
        tx = self._tx("card")
        charge = card_charge(100000, brand="Unknown")
        charge["last_transaction"].pop("installments")
        with self._mock(order(charge)):
            tx._pagarme_create_order("token_abc")
        self.assertFalse(tx.card_brand_id)
        self.assertEqual(tx.installments, 1)

    def test_not_authorized(self):
        tx = self._tx("card")
        charge = card_charge(
            100000,
            status="failed",
            last_status="not_authorized",
            message="Cartao sem limite",
        )
        with self._mock(order(charge)):
            tx._pagarme_create_order("token_abc")
        self.assertEqual(tx.state, "error")
        self.assertIn("Cartao sem limite", tx.state_message)

    def test_failure_with_gateway_errors(self):
        tx = self._tx("card")
        charge = card_charge(
            100000, status="failed", last_status="with_error", message=""
        )
        charge["last_transaction"]["gateway_response"] = {
            "errors": [{"message": "Invalid card"}]
        }
        with self._mock(order(charge)):
            tx._pagarme_create_order("token_abc")
        self.assertIn("Invalid card", tx.state_message)
        tx = self._tx("card", reference="empty")
        charge = card_charge(
            100000, status="failed", last_status="with_error", message=""
        )
        with self._mock(order(charge)):
            tx._pagarme_create_order("token_abc")
        self.assertIn("not authorized", tx.state_message)

    def test_pending_and_unknown_status(self):
        tx = self._tx("card")
        with self._mock(
            order(
                card_charge(100000, status="processing", last_status="waiting_capture")
            )
        ):
            tx._pagarme_create_order("token_abc")
        self.assertEqual(tx.state, "authorized")
        tx = self._tx("card", reference="pending")
        with self._mock(order(card_charge(100000, status="pending", last_status="x"))):
            tx._pagarme_create_order("token_abc")
        self.assertEqual(tx.state, "pending")
        tx = self._tx("card", reference="weird")
        with self._mock(order(card_charge(100000, status="strange"))):
            tx._pagarme_create_order("token_abc")
        self.assertEqual(tx.state, "error")

    def test_canceled(self):
        tx = self._tx("card")
        with self._mock(order(card_charge(100000, status="canceled"))):
            tx._pagarme_create_order("token_abc")
        self.assertEqual(tx.state, "cancel")

    def test_chargeback(self):
        tx = self._tx("card")
        with self._mock(order(card_charge(100000))):
            tx._pagarme_create_order("token_abc")
        with self._mock(order(card_charge(100000, status="chargedback"))):
            tx._pagarme_refresh()
        self.assertEqual(tx.state, "done")
        tx = self._tx("card", reference="cb2")
        with self._mock(order(card_charge(100000, status="pending", last_status="x"))):
            tx._pagarme_create_order("token_abc")
        with self._mock(order(card_charge(100000, status="chargedback"))):
            tx._pagarme_refresh()
        self.assertEqual(tx.state, "error")

    def test_api_error_is_raised_for_the_card(self):
        tx = self._tx("card")
        with (
            patch(
                "odoo.addons.payment_pagarme.models.payment_provider.PaymentProvider._pagarme_make_request",
                side_effect=ValidationError("Pagar.me: refused"),
            ),
            self.assertRaisesRegex(ValidationError, "refused"),
        ):
            tx._pagarme_create_order("token_abc")
        self.assertEqual(tx.state, "draft")


@tagged("post_install", "-at_install")
class TestThreeDS(PagarmeCommon):
    def _auth(self, mode, result):
        self.provider.pagarme_3ds = mode
        return self._tx(
            "card", reference=f"{mode}-{result}"
        )._pagarme_get_card_authentication(result)

    def test_off(self):
        self.assertIsNone(
            self._auth("off", {"trans_status": "Y", "tds_server_trans_id": "1"})
        )

    def test_frictionless_and_challenge_both_authenticate(self):
        for status in ("Y", "A", "C"):
            auth = self._auth(
                "on", {"trans_status": status, "tds_server_trans_id": "tds-1"}
            )
            self.assertEqual(
                auth,
                {
                    "type": "threed_secure",
                    "threed_secure": {"mpi": "pagarme", "transaction_id": "tds-1"},
                },
            )

    def test_unavailable_goes_without_authentication(self):
        self.assertIsNone(
            self._auth("on", {"trans_status": "U", "tds_server_trans_id": "1"})
        )
        self.assertIsNone(self._auth("on", None))

    def test_refused_or_canceled(self):
        for result in (
            {"trans_status": "N", "tds_server_trans_id": "1"},
            {"trans_status": "R", "tds_server_trans_id": "1"},
            {
                "trans_status": "C",
                "tds_server_trans_id": "1",
                "challenge_canceled": True,
            },
        ):
            with self.assertRaisesRegex(ValidationError, "not completed"):
                self._auth("on", result)

    def test_required(self):
        self.assertTrue(
            self._auth("required", {"trans_status": "Y", "tds_server_trans_id": "1"})
        )
        for result in (
            {"trans_status": "A", "tds_server_trans_id": "1"},
            {"trans_status": "Y"},
            None,
        ):
            with self.assertRaisesRegex(ValidationError, "must be authenticated"):
                self._auth("required", result)

    def test_authentication_goes_into_the_order(self):
        self.provider.pagarme_3ds = "on"
        tx = self._tx("card")
        auth = tx._pagarme_get_card_authentication(
            {"trans_status": "Y", "tds_server_trans_id": "tds-1"}
        )
        with self._mock(order(card_charge(100000))) as request:
            tx._pagarme_create_order("token_abc", auth)
        credit_card = request.call_args[0][1]["payments"][0]["credit_card"]
        self.assertEqual(
            credit_card["authentication"]["threed_secure"]["transaction_id"], "tds-1"
        )


@tagged("post_install", "-at_install")
class TestCaptureVoidRefund(PagarmeCommon):
    def _authorized(self, **values):
        self.provider.capture_manually = True
        tx = self._tx("card", **values)
        charge = card_charge(
            100000, status="pending", last_status="authorized_pending_capture"
        )
        with self._mock(order(charge)):
            tx._pagarme_create_order("token_abc")
        self.assertEqual(tx.state, "authorized")
        return tx

    def _done(self, **values):
        tx = self._tx("card", **values)
        with self._mock(order(card_charge(100000))):
            tx._pagarme_create_order("token_abc")
        return tx

    def test_capture(self):
        tx = self._authorized()
        with self._mock(card_charge(100000)) as request:
            tx._send_capture_request()
        self.assertEqual(request.call_args[0][0], "charges/ch_card1/capture")
        self.assertEqual(tx.state, "done")

    def test_void(self):
        tx = self._authorized()
        with self._mock(
            card_charge(100000, status="canceled", last_status="voided")
        ) as request:
            tx._send_void_request()
        self.assertEqual(request.call_args[1]["method"], "DELETE")
        self.assertEqual(tx.state, "cancel")

    def test_other_providers_skip_requests(self):
        tx = self._create_transaction("redirect", provider_id=self.dummy_provider.id)
        with patch(
            "odoo.addons.payment_pagarme.models.payment_provider.PaymentProvider._pagarme_make_request"
        ) as request:
            tx._send_capture_request()
            tx._send_void_request()
            tx._send_refund_request()
        request.assert_not_called()

    def test_partial_refund(self):
        tx = self._done()
        answer = card_charge(
            100000, last_status="partial_refunded", canceled_amount=30000
        )
        with self._mock(answer) as request:
            refund = tx._send_refund_request(amount_to_refund=300.0)
        self.assertEqual(request.call_args[0][1], {"amount": 30000})
        self.assertEqual(refund.operation, "refund")
        self.assertEqual(refund.state, "done")
        self.assertEqual(refund.amount, -300.0)

    def test_full_refund_with_interest_cancels_the_whole_charge(self):
        tx = self._tx(
            "card",
            installments=6,
            installment_interest_amount=80.0,
            installment_interest_bearer="customer",
        )
        with self._mock(order(card_charge(108000, installments=6))):
            tx._pagarme_create_order("token_abc")
        answer = card_charge(108000, status="canceled", last_status="refunded")
        with self._mock(answer) as request:
            refund = tx._send_refund_request()
        self.assertIsNone(request.call_args[0][1])
        self.assertEqual(refund.state, "done")

    def test_refund_in_error_and_pending(self):
        tx = self._done()
        with self._mock(card_charge(100000, last_status="error_on_refunding")):
            refund = tx._send_refund_request(amount_to_refund=100.0)
        self.assertEqual(refund.state, "error")
        with self._mock(card_charge(100000, last_status="waiting_cancellation")):
            refund = tx._send_refund_request(amount_to_refund=100.0)
        self.assertEqual(refund.state, "pending")

    def test_refund_made_at_the_dashboard(self):
        tx = self._done()
        charge = card_charge(
            100000, last_status="partial_refunded", canceled_amount=25000
        )
        with self._mock(order(charge)):
            tx._pagarme_refresh()
        refunds = self.env["payment.transaction"].search(
            [("source_transaction_id", "=", tx.id)]
        )
        self.assertEqual(refunds.mapped("amount"), [-250.0])
        self.assertEqual(refunds.state, "done")
        # The same notification again creates nothing.
        with self._mock(order(charge)):
            tx._pagarme_refresh()
        self.assertEqual(
            self.env["payment.transaction"].search_count(
                [("source_transaction_id", "=", tx.id)]
            ),
            1,
        )


@tagged("post_install", "-at_install")
class TestCardRoutes(PagarmeCommon, PaymentHttpCommon):
    def _rpc(self, route, data):
        """The `result` of a JSON-RPC call, or None when the route raised."""
        response = self.opener.post(
            self._build_url(route),
            json={"jsonrpc": "2.0", "method": "call", "params": data},
        )
        return response.json().get("result")

    def _payload(self, tx, **extra):
        values = tx._get_processing_values()
        return {
            "reference": tx.reference,
            "access_token": values["access_token"],
            "card_token": "token_abc",
            **extra,
        }

    def test_payment_route(self):
        tx = self._tx("card")
        data = self._payload(tx)
        with self._mock(order(card_charge(100000))):
            result = self._rpc("/payment/pagarme/payment", data)
        self.assertEqual(result, {"state": "done"})
        self.assertEqual(tx.state, "done")

    def test_payment_route_with_3ds(self):
        self.provider.pagarme_3ds = "on"
        tx = self._tx("card")
        data = self._payload(
            tx, tds_result={"trans_status": "Y", "tds_server_trans_id": "tds-1"}
        )
        with self._mock(order(card_charge(100000))) as request:
            self._rpc("/payment/pagarme/payment", data)
        credit_card = request.call_args[0][1]["payments"][0]["credit_card"]
        self.assertEqual(credit_card["authentication"]["type"], "threed_secure")

    def test_payment_route_rejects_a_forged_token(self):
        tx = self._tx("card")
        data = {**self._payload(tx), "access_token": "forged"}
        with self._mock(order(card_charge(100000))) as request:
            response = self._rpc("/payment/pagarme/payment", data)
        request.assert_not_called()
        self.assertEqual(tx.state, "draft")
        self.assertIsNone(response)

    def test_payment_route_does_not_charge_twice(self):
        tx = self._tx("card")
        data = self._payload(tx)
        with self._mock(order(card_charge(100000))) as request:
            self._rpc("/payment/pagarme/payment", data)
            self._rpc("/payment/pagarme/payment", data)
        self.assertEqual(request.call_count, 1)

    def test_tds_token_route(self):
        self.provider.pagarme_3ds = "on"
        tx = self._tx("card")
        data = {k: v for k, v in self._payload(tx).items() if k != "card_token"}
        answer = MagicMock()
        answer.json.return_value = {"tds_token": "tds-token-1"}
        with patch(TDS_GET, return_value=answer) as get:
            result = self._rpc("/payment/pagarme/tds_token", data)
        self.assertEqual(result, {"token": "tds-token-1"})
        self.assertIn("3ds-sdx.stone.com.br", get.call_args[0][0])

    @mute_logger("odoo.addons.payment_pagarme.controllers.main")
    def test_tds_token_failure_and_disabled(self):
        tx = self._tx("card")
        data = {k: v for k, v in self._payload(tx).items() if k != "card_token"}
        route = "/payment/pagarme/tds_token"
        with patch(TDS_GET) as get:
            self.assertIsNone(self._rpc(route, data))
        get.assert_not_called()
        self.provider.pagarme_3ds = "on"
        with patch(TDS_GET, side_effect=requests.exceptions.Timeout):
            self.assertIsNone(self._rpc(route, data))
