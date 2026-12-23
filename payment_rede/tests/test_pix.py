# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re
from datetime import date
from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import MAKE_REQUEST, RedeCommon

COPY_PASTE = "00020101021226720014br.gov.bcb.pix2550bx.com.br/pix/8b3da2f3"
TID = "40402307310827210012"


def pix_created(**values):
    response = {
        "reference": "ODOO1",
        "tid": TID,
        "amount": 100000,
        "qrCodeResponse": {
            "dateTimeExpiration": "2026-11-29T16:48:00-03:00",
            "qrCodeImage": "iVBORw0KGgo",
            "qrCodeData": COPY_PASTE,
        },
        "returnCode": "00",
        "returnMessage": "Success.",
    }
    response.update(values)
    return response


def pix_pending():
    return {
        "qrCodeResponse": {
            "returnCode": "00",
            "kind": "Pix",
            "reference": "ODOO1",
            "amount": 100000,
            "tid": TID,
            "status": "Pending",
            "expirationQrCode": "2026-11-29T16:48:00",
            "qrCodeData": COPY_PASTE,
        }
    }


def pix_approved(**values):
    data = {
        "returnCode": "00",
        "kind": "Pix",
        "status": "Approved",
        "reference": "ODOO1",
        "tid": TID,
        "amount": 100000,
        "txid": "RERO8044890090104480CV94HGTH46B6BD2",
    }
    data.update(values)
    return {"authorization": data}


@tagged("post_install", "-at_install")
class TestRedePix(RedeCommon):
    def _pix_tx(self, **values):
        return self._create_rede_tx(self.pix, **values)

    def _issue(self, tx, response=None):
        with patch(MAKE_REQUEST, return_value=response or pix_created()) as request:
            tx._rede_send_pix()
        return request

    def test_qr_code_is_issued(self):
        tx = self._pix_tx()
        request = self._issue(tx)
        endpoint, payload = request.call_args.args
        self.assertEqual(endpoint, "transactions")
        self.assertEqual(payload["kind"], "pix")
        self.assertEqual(payload["amount"], 100000)
        self.assertEqual(payload["reference"], tx.rede_reference)
        self.assertRegex(
            payload["qrCode"]["dateTimeExpiration"],
            r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}$",
        )
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.pix_copia_cola, COPY_PASTE)
        self.assertEqual(tx.txid, TID)
        self.assertEqual(tx.provider_reference, TID)
        self.assertEqual(tx.due_date, date(2026, 11, 29))
        self.assertTrue(tx.is_boleto_payment)
        self.assertTrue(tx._l10n_br_shows_payment_instructions())

    def test_validity_follows_the_provider(self):
        self.rede.rede_pix_expiration_minutes = 30
        tx = self._pix_tx()
        request = self._issue(tx)
        expiration = request.call_args.args[1]["qrCode"]["dateTimeExpiration"]
        self.assertTrue(re.match(r"\d{4}-\d{2}-\d{2}T", expiration))

    def test_qr_code_refused(self):
        tx = self._pix_tx()
        self._issue(tx, {"returnCode": "3090", "returnMessage": "Invalid PIX Key"})
        self.assertEqual(tx.state, "error")
        self.assertIn("3090", tx.state_message)

    def test_paid(self):
        tx = self._pix_tx()
        self._issue(tx)
        with patch(MAKE_REQUEST, return_value=pix_approved()) as consult:
            tx._rede_sync()
        self.assertEqual(consult.call_args.args[0], f"transactions/{TID}")
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.txid, "RERO8044890090104480CV94HGTH46B6BD2")
        self.assertFalse(tx._l10n_br_shows_payment_instructions())

    def test_paid_with_another_amount(self):
        tx = self._pix_tx()
        self._issue(tx)
        with patch(MAKE_REQUEST, return_value=pix_approved(amount=5)):
            tx._rede_sync()
        self.assertEqual(tx.state, "error")

    def test_still_waiting(self):
        tx = self._pix_tx()
        self._issue(tx)
        with patch(MAKE_REQUEST, return_value=pix_pending()):
            tx._rede_sync()
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.pix_copia_cola, COPY_PASTE)

    def test_pending_query_sets_the_code_when_missing(self):
        tx = self._pix_tx()
        tx.provider_reference = TID
        with patch(MAKE_REQUEST, return_value=pix_pending()):
            tx._rede_sync()
        self.assertEqual(tx.pix_copia_cola, COPY_PASTE)
        self.assertEqual(tx.state, "pending")

    def test_expired(self):
        tx = self._pix_tx()
        self._issue(tx)
        with patch(
            MAKE_REQUEST,
            return_value={"returnCode": "3036", "returnMessage": "QrCode Expired."},
        ):
            tx._rede_sync()
        self.assertEqual(tx.state, "cancel")

    def test_canceled(self):
        tx = self._pix_tx()
        self._issue(tx)
        with patch(MAKE_REQUEST, return_value=pix_approved(status="Canceled")):
            tx._rede_sync()
        self.assertEqual(tx.state, "cancel")

    def test_unknown_to_rede(self):
        tx = self._pix_tx()
        self._issue(tx)
        with patch(MAKE_REQUEST, return_value={"returnCode": "78"}):
            tx._rede_sync()
        self.assertEqual(tx.state, "pending")

    def test_sent_twice(self):
        tx = self._pix_tx()
        self._issue(tx)
        with self.assertRaises(ValidationError):
            self._issue(tx)
