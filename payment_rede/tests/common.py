# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo.addons.payment.tests.common import PaymentCommon

from ..models import payment_provider

MAKE_REQUEST = (
    "odoo.addons.payment_rede.models.payment_provider"
    ".PaymentProvider._rede_make_request"
)

CARD = {
    "number": "5448 2800 0000 0007",
    "holder": "Joao da Silva",
    "expMonth": "12",
    "expYear": "2030",
    "cvv": "235",
}
BROWSER = {
    "colorDepth": 24,
    "language": "pt-BR",
    "screenHeight": 800,
    "screenWidth": 1280,
    "timeZoneOffset": 3,
    "javaEnabled": False,
}


LOST_ANSWER = "timeout"
DOWN = "down"


def authorization(**values):
    """The answer of Rede to an authorization, as in its documentation."""
    response = {
        "reference": "ODOO1",
        "tid": "8345000363484052380",
        "nsu": "663206341",
        "dateTime": "2026-11-28T08:54:00.000-03:00",
        "amount": 100000,
        "cardBin": "544828",
        "last4": "0007",
        "returnCode": "00",
        "returnMessage": "Success.",
        "brand": {
            "name": "Mastercard.",
            "returnCode": "00",
            "returnMessage": "Success.",
            "brandTid": "226332",
            "authorizationCode": "186376",
        },
    }
    response.update(values)
    return response


def query(status="Approved", **values):
    """The answer of the query by tid or by order code."""
    data = authorization(status=status, kind="credit", currency="BRL")
    data.update(values)
    return {"requestDateTime": "2026-11-28T09:00:00.000-03:00", "authorization": data}


class RedeCommon(PaymentCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.currency = cls._prepare_currency("BRL")
        cls.rede = cls._prepare_provider(
            "rede",
            update_values={"rede_pv": "12345678", "rede_integration_key": "secret"},
        )
        cls.provider = cls.rede
        cls.card = cls.env.ref("payment.payment_method_card")
        cls.pix = cls.env.ref("payment.payment_method_pix")
        (cls.card + cls.pix).write({"active": True})
        cls.payment_method_id = cls.card.id
        cls.amount = 1000.0
        cls.reference = "Test Rede"
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Maria Souza",
                "email": "maria@example.com",
                "vat": "123.456.789-09",
                "mobile": "+55 (11) 98765-4321",
                "street_name": "Rua das Flores",
                "street_number": "100",
                "district": "Centro",
                "city": "Sao Paulo",
                "zip": "01001-000",
                "state_id": cls.env.ref("base.state_br_sp").id,
                "country_id": cls.env.ref("base.br").id,
            }
        )

    def setUp(self):
        super().setUp()
        payment_provider._TOKEN_CACHE.clear()
        self.addCleanup(payment_provider._TOKEN_CACHE.clear)

    def _create_rede_tx(self, method=None, **values):
        values.setdefault("payment_method_id", (method or self.card).id)
        tx = self._create_transaction("direct", **values)
        tx.write({"rede_reference": f"ODOO{tx.id}"})
        return tx

    def _send(self, tx, response, **kwargs):
        """Send the card of `tx`, Rede answering `response`; return the request."""
        with patch(MAKE_REQUEST, return_value=response) as request:
            url = tx._rede_send_card_payment(CARD, **kwargs)
        return url, request
