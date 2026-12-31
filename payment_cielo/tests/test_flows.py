# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo import Command
from odoo.tests import JsonRpcException, tagged
from odoo.tools import mute_logger

from odoo.addons.payment.tests.http_common import PaymentHttpCommon

from .common import (
    PAYMENT_ID,
    REQUEST,
    CieloCommon,
    pix_response,
    sale_response,
)

TOKEN = (
    "odoo.addons.payment_cielo.models.payment_provider.PaymentProvider."
    "_cielo_get_3ds_access_token"
)


@tagged("post_install", "-at_install")
class TestFlows(CieloCommon, PaymentHttpCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.plan = cls.env["payment.installment.plan"].create(
            {
                "name": "Up to 12x",
                "provider_ids": [Command.set(cls.cielo.ids)],
                "payment_method_ids": [Command.set(cls.card.ids)],
                "currency_id": cls.currency_brl.id,
                "line_ids": [
                    Command.create({"installments": 3}),
                    Command.create(
                        {
                            "installments": 12,
                            "interest_percent": 10.0,
                            "interest_bearer": "customer",
                        }
                    ),
                ],
            }
        )

    def _route_values(self, method, **extra):
        values = self._prepare_transaction_values(method.id, None, "direct")
        values["tokenization_requested"] = False
        values.update(extra)
        return values

    def _card_tx(self, **extra):
        processing_values = self._get_processing_values(
            **self._route_values(self.card, **extra)
        )
        return processing_values, self._get_tx(processing_values["reference"])

    def _pay(self, processing_values, **extra):
        return self.make_jsonrpc_request(
            self._build_url("/payment/cielo/payment"),
            {
                "reference": processing_values["reference"],
                "partner_id": processing_values["partner_id"],
                "access_token": processing_values["access_token"],
                "card_data": self.card_data,
                **extra,
            },
        )

    # === Checkout === #

    def test_payment_form_renders_the_card_fields_and_the_selector(self):
        self.env.ref("payment.payment_method_card").active = True
        response = self._portal_pay(**self._prepare_pay_values())
        self.assertEqual(response.status_code, 200)
        self.assertIn("o_cielo_form", response.text)
        self.assertIn("o_card_number", response.text)
        self.assertIn('name="o_payment_installments"', response.text)
        self.assertIn("data-cielo-inline-form-values", response.text)

    def test_card_payment_through_the_routes(self):
        processing_values, tx = self._card_tx(installments=12)
        self.assertEqual(tx.installments, 12)
        self.assertEqual(tx.amount_charged, 1100.0)
        with patch(REQUEST, return_value=sale_response(Installments=12)) as request:
            self._pay(processing_values)
        payment = self._sent(request)["Payment"]
        self.assertEqual(payment["Installments"], 12)
        self.assertEqual(payment["Interest"], "ByIssuer")
        self.assertEqual(payment["Amount"], 100000)
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.acquirer_reference, "4510712")

    @mute_logger("odoo.http")
    def test_card_payment_with_a_tampered_token(self):
        processing_values, tx = self._card_tx()
        processing_values["access_token"] = "tampered"
        with self.assertRaises(JsonRpcException):
            self._pay(processing_values)
        self.assertEqual(tx.state, "draft")

    @mute_logger("odoo.http")
    def test_unknown_reference(self):
        processing_values, _tx = self._card_tx()
        processing_values["reference"] = "unknown"
        with self.assertRaises(JsonRpcException):
            self._pay(processing_values)

    @mute_logger("odoo.http")
    def test_a_payment_is_not_made_twice(self):
        processing_values, tx = self._card_tx()
        with patch(REQUEST, return_value=sale_response()):
            self._pay(processing_values)
        with patch(REQUEST) as request, self.assertRaises(JsonRpcException):
            self._pay(processing_values)
        request.assert_not_called()
        self.assertEqual(tx.state, "done")

    def test_pix_through_the_transaction_route(self):
        with patch(REQUEST, return_value=pix_response()):
            processing_values = self._get_processing_values(
                **self._route_values(self.pix)
            )
        tx = self._get_tx(processing_values["reference"])
        self.assertEqual(tx.state, "pending")
        self.assertTrue(tx.pix_copia_cola)
        self.assertTrue(processing_values["access_token"])

    # === 3DS === #

    def test_3ds_params_through_the_route(self):
        self.cielo.cielo_3ds_mode = "optional"
        processing_values, _tx = self._card_tx()
        data = {
            "reference": processing_values["reference"],
            "partner_id": processing_values["partner_id"],
            "access_token": processing_values["access_token"],
        }
        with patch(TOKEN, return_value="jwt"):
            params = self.make_jsonrpc_request(
                self._build_url("/payment/cielo/3ds_params"), data
            )
        self.assertEqual(params["access_token"], "jwt")
        self.assertEqual(params["fields"]["bpmpi_totalamount"], "100000")

    @mute_logger("odoo.http")
    def test_3ds_params_of_a_payment_already_made(self):
        self.cielo.cielo_3ds_mode = "optional"
        processing_values, tx = self._card_tx()
        with patch(REQUEST, return_value=sale_response()):
            self._pay(processing_values)
        with self.assertRaises(JsonRpcException):
            self.make_jsonrpc_request(
                self._build_url("/payment/cielo/3ds_params"),
                {
                    "reference": tx.reference,
                    "partner_id": processing_values["partner_id"],
                    "access_token": processing_values["access_token"],
                },
            )

    @mute_logger("odoo.http")
    def test_card_payment_requires_3ds(self):
        self.cielo.cielo_3ds_mode = "required"
        processing_values, tx = self._card_tx()
        with patch(REQUEST) as request, self.assertRaises(JsonRpcException):
            self._pay(processing_values)
        request.assert_not_called()
        self.assertEqual(tx.state, "draft")
        with patch(REQUEST, return_value=sale_response()) as request:
            self._pay(
                processing_values,
                external_authentication={
                    "Cavv": "abc",
                    "Eci": "05",
                    "Version": "2.2.0",
                },
            )
        self.assertTrue(self._sent(request)["Payment"]["Authenticate"])
        self.assertEqual(tx.state, "done")

    # === Webhook === #

    def _notify(self, data=None, raw=None):
        return self.opener.post(
            self._build_url("/payment/cielo/webhook"),
            data=raw,
            json=data,
        )

    def _pending_pix(self):
        tx = self._tx(payment_method_id=self.pix.id)
        with patch(REQUEST, return_value=pix_response()):
            self._processing_values(tx)
        return tx

    def test_webhook_queries_the_payment(self):
        tx = self._pending_pix()
        with patch(REQUEST, return_value=pix_response(status=2)) as request:
            response = self._notify({"PaymentId": PAYMENT_ID, "ChangeType": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(request.call_args.args[0], f"/1/sales/{PAYMENT_ID}")
        self.assertEqual(request.call_args.kwargs["query"], True)
        self.assertEqual(tx.state, "done")
        # The same notification again changes nothing.
        with patch(REQUEST, return_value=pix_response(status=2)):
            response = self._notify({"PaymentId": PAYMENT_ID, "ChangeType": 1})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(tx.state, "done")

    def test_webhook_ignores_other_changes(self):
        tx = self._pending_pix()
        with patch(REQUEST) as request:
            response = self._notify({"PaymentId": PAYMENT_ID, "ChangeType": 3})
        self.assertEqual(response.status_code, 200)
        request.assert_not_called()
        self.assertEqual(tx.state, "pending")

    @mute_logger("odoo.addons.payment_cielo.controllers.main")
    def test_webhook_rejects_what_it_cannot_use(self):
        with patch(REQUEST) as request:
            self.assertEqual(self._notify({"ChangeType": 1}).status_code, 400)
            self.assertEqual(self._notify(raw="not json").status_code, 400)
            self.assertEqual(self._notify(["x"]).status_code, 400)
            unknown = self._notify({"PaymentId": "unknown", "ChangeType": 1})
        self.assertEqual(unknown.status_code, 404)
        request.assert_not_called()

    @mute_logger("odoo.addons.payment_cielo.controllers.main")
    def test_webhook_answers_an_error_when_cielo_does_not(self):
        from odoo.exceptions import ValidationError

        tx = self._pending_pix()
        with patch(REQUEST, side_effect=ValidationError("down")):
            response = self._notify({"PaymentId": PAYMENT_ID, "ChangeType": 1})
        self.assertEqual(response.status_code, 500)
        self.assertEqual(tx.state, "pending")
