# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import timedelta
from unittest.mock import patch

from odoo import fields
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import (
    BARCODE,
    PAYMENT_ID,
    PIX_CODE,
    REQUEST,
    CieloCommon,
    boleto_response,
    pix_response,
    void_response,
)

LOGGER = "odoo.addons.payment_cielo.models.payment_transaction"


@tagged("post_install", "-at_install")
class TestPix(CieloCommon):
    def _checkout(self, response=None, **values):
        tx = self._tx(payment_method_id=self.pix.id, **values)
        with patch(REQUEST, return_value=response or pix_response()) as request:
            processing_values = self._processing_values(tx)
        return tx, request, processing_values

    def test_pix_is_issued_at_the_checkout(self):
        tx, request, processing_values = self._checkout()
        payload = self._sent(request)
        self.assertEqual(request.call_args.args[0], "/1/sales")
        self.assertEqual(
            payload["Payment"],
            {
                "Type": "Pix",
                "Provider": "Cielo2",
                "Amount": 100000,
                "QrCode": {"Expiration": 86400},
            },
        )
        self.assertNotIn("Email", payload["Customer"])
        self.assertEqual(payload["Customer"]["Identity"], "12345678909")
        self.assertTrue(processing_values["access_token"])
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.provider_reference, PAYMENT_ID)
        self.assertEqual(tx.pix_copia_cola, PIX_CODE)
        self.assertEqual(tx.txid, PAYMENT_ID)
        self.assertTrue(tx.is_boleto_payment)
        self.assertEqual(tx.due_date, fields.Date.context_today(tx) + timedelta(days=1))
        self.assertTrue(tx._l10n_br_shows_payment_instructions())

    def test_legacy_pix_provider_takes_no_expiration(self):
        self.cielo.cielo_pix_provider = "Cielo30"
        _tx, request, _values = self._checkout()
        self.assertEqual(self._sent(request)["Payment"]["Provider"], "Cielo30")
        self.assertNotIn("QrCode", self._sent(request)["Payment"])

    def test_expiration_is_limited_to_a_day(self):
        tx = self._tx(payment_method_id=self.pix.id)
        self.cielo.cielo_pix_expiration = 10
        self.assertEqual(tx._cielo_pix_expiration(), 600)
        self.cielo.cielo_pix_expiration = 5000
        self.assertEqual(tx._cielo_pix_expiration(), 86400)

    def test_pix_is_issued_once(self):
        tx, _request, _values = self._checkout()
        with patch(REQUEST) as request:
            self._processing_values(tx)
        request.assert_not_called()

    def test_paid_pix(self):
        tx, _request, _values = self._checkout()
        tx._handle_notification_data("cielo", {"response": pix_response(status=2)})
        self.assertEqual(tx.state, "done")

    def test_refunded_pix_stays_done(self):
        tx, _request, _values = self._checkout()
        tx._handle_notification_data("cielo", {"response": pix_response(status=2)})
        tx._handle_notification_data("cielo", {"response": pix_response(status=11)})
        self.assertEqual(tx.state, "done")

    def test_pix_refund_is_a_partial_void(self):
        tx, _request, _values = self._checkout()
        tx._handle_notification_data("cielo", {"response": pix_response(status=2)})
        with patch(REQUEST, return_value=void_response(2, "0")) as request:
            refund = tx._send_refund_request(amount_to_refund=100.0)
        self.assertEqual(
            request.call_args.args[0], f"/1/sales/{PAYMENT_ID}/void?amount=10000"
        )
        self.assertEqual(refund.state, "done")

    def test_pix_removed_is_canceled(self):
        tx, _request, _values = self._checkout()
        tx._handle_notification_data("cielo", {"response": pix_response(status=10)})
        self.assertEqual(tx.state, "cancel")

    @mute_logger(LOGGER)
    def test_pix_that_could_not_be_issued(self):
        response = pix_response(status=0)
        response["Payment"]["ReturnMessage"] = "unavailable"
        tx, _request, _values = self._checkout(response)
        self.assertEqual(tx.state, "error")


@tagged("post_install", "-at_install")
class TestBoleto(CieloCommon):
    def _checkout(self, response=None, **values):
        tx = self._tx(payment_method_id=self.boleto.id, **values)
        with patch(REQUEST, return_value=response or boleto_response()) as request:
            self._processing_values(tx)
        return tx, request

    def test_boleto_is_issued_at_the_checkout(self):
        self.cielo.cielo_boleto_instructions = "Do not accept after the due date"
        tx, request = self._checkout()
        payload = self._sent(request)
        payment = payload["Payment"]
        due_date = fields.Date.context_today(tx) + timedelta(days=3)
        self.assertEqual(payment["Type"], "Boleto")
        self.assertEqual(payment["Provider"], "Bradesco2")
        self.assertEqual(payment["Amount"], 100000)
        self.assertEqual(payment["BoletoNumber"], tx.id)
        self.assertEqual(payment["ExpirationDate"], str(due_date))
        self.assertEqual(payment["Assignor"], self.cielo.company_id.partner_id.name)
        self.assertEqual(payment["Instructions"], "Do not accept after the due date")
        self.assertEqual(payload["Customer"]["Name"], "Maria Souza")
        self.assertEqual(payload["Customer"]["Address"]["ZipCode"], "01001000")
        self.assertEqual(payload["Customer"]["Address"]["State"], "SP")
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.provider_reference, PAYMENT_ID)
        self.assertEqual(
            tx.digitable_line, "00090.49420 50100.000004 12006.565605 1 62880000015700"
        )
        self.assertEqual(tx.barcode, BARCODE)
        self.assertEqual(tx.our_number, "1000000012-8")
        self.assertEqual(tx.due_date, fields.Date.to_date("2035-12-31"))
        self.assertIn("reenvia.asp", tx.provider_technical_info)
        self.assertTrue(tx.is_boleto_payment)

    def test_boleto_of_banco_do_brasil_has_no_digitable_line(self):
        self.cielo.cielo_boleto_provider = "BancoDoBrasil3"
        tx, request = self._checkout(boleto_response(digitable_line=False))
        payload = self._sent(request)
        self.assertEqual(payload["Payment"]["Provider"], "BancoDoBrasil3")
        self.assertEqual(payload["Customer"]["Name"], "MARIA SOUZA")
        # The digitable line is worked out from the barcode.
        self.assertEqual(
            tx.digitable_line, "00090494205010000000412006565605162880000015700"
        )

    def test_boleto_keeps_the_due_date_asked(self):
        due_date = fields.Date.context_today(
            self.env["payment.transaction"]
        ) + timedelta(days=10)
        tx, request = self._checkout(due_date=due_date, boleto_instructions="Pay")
        payment = self._sent(request)["Payment"]
        self.assertEqual(payment["ExpirationDate"], str(due_date))
        self.assertEqual(payment["Instructions"], "Pay")

    def test_paid_boleto(self):
        tx, _request = self._checkout()
        tx._handle_notification_data("cielo", {"response": boleto_response(status=2)})
        self.assertEqual(tx.state, "done")

    @mute_logger(LOGGER)
    def test_aborted_boleto(self):
        tx, _request = self._checkout()
        tx._handle_notification_data("cielo", {"response": boleto_response(status=13)})
        self.assertEqual(tx.state, "error")
