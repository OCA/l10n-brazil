# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
from contextlib import contextmanager
from unittest.mock import patch

import requests

from odoo.addons.payment.tests.common import PaymentCommon

REQUEST = "odoo.addons.payment_pagseguro.models.payment_provider.requests.request"
DOWNLOAD = "odoo.addons.payment_pagseguro.models.payment_transaction.requests.get"
QR_TEXT = "00020101021226850014br.gov.bcb.pix2563api-h.pagseguro.com/pix/v2/ABC5204"
BARCODE = "08197081080010000001701152240436612400000034343"
PDF_URL = "https://boleto.pagseguro.com.br/6dd9494e.pdf"


class FakeResponse:
    def __init__(self, body=None, status=200, text=None):
        self.status_code = status
        self.ok = status < 400
        self._body = body
        self.content = b"" if body is None and text is None else b"x"
        self.text = text if text is not None else json.dumps(body)

    def json(self):
        if self._body is None:
            raise ValueError("no JSON")
        return self._body

    def raise_for_status(self):
        if not self.ok:
            raise requests.exceptions.HTTPError(str(self.status_code))


class FakeApi:
    """Answers of PagBank in the order they are asked for, and the calls made."""

    def __init__(self):
        self.answers = []
        self.calls = []

    def queue(self, *answers):
        self.answers.extend(answers)

    def __call__(self, method, url, json=None, headers=None, timeout=None):
        self.calls.append({"method": method, "url": url, "json": json})
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer if isinstance(answer, FakeResponse) else FakeResponse(answer)

    def paths(self):
        return [(c["method"], c["url"].split(".com/", 1)[-1]) for c in self.calls]


@contextmanager
def fake_api(*answers):
    api = FakeApi()
    api.queue(*answers)
    with patch(REQUEST, api):
        yield api


def charge(reference, status="PAID", method="CREDIT_CARD", value=10000, **extra):
    """A charge as PagBank answers it."""
    payment_method = {"type": method}
    if method == "CREDIT_CARD":
        payment_method.update(
            installments=extra.pop("installments", 1),
            card={"brand": extra.pop("brand", "visa"), "last_digits": "1111"},
        )
    payment_method.update(extra.pop("payment_method", {}))
    result = {
        "id": "CHAR_1",
        "reference_id": reference,
        "status": status,
        "amount": {"value": value, "currency": "BRL"},
        "payment_response": {
            "code": "20000",
            "message": "SUCESSO",
            "reference": "032416400102",
            "raw_data": {"nsu": "032416400102", "authorization_code": "A1B2C3"},
        },
        "payment_method": payment_method,
    }
    result.update(extra)
    return result


def order(reference, charge_data):
    return {"id": "ORDE_1", "reference_id": reference, "charges": [charge_data]}


class PagseguroCommon(PaymentCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.currency = cls._prepare_currency("BRL")
        cls.provider = cls._prepare_provider(
            "pagseguro",
            update_values={
                "pagseguro_token": "TOKEN",
                "pagseguro_public_key": "PUBLIC-KEY",
                "pagseguro_soft_descriptor": "My Store Name Too Long",
                "is_published": True,
            },
        )
        cls.pagseguro = cls.provider
        cls.card = cls.env.ref("payment.payment_method_card")
        cls.pix = cls.env.ref("payment.payment_method_pix")
        cls.boleto = cls.env.ref("payment.payment_method_boleto")
        cls.payment_method = cls.card
        cls.payment_method_id = cls.card.id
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
        cls.amount = 100.0

    def _processing_values(self, tx):
        # The access token needs a request, which a model test does not have.
        with patch(
            "odoo.addons.payment.utils.generate_access_token", return_value="ACCESS"
        ):
            return tx._get_processing_values()

    def _tx(self, method=None, reference="TX-1", **values):
        method = method or self.card
        flow = "direct"
        return self._create_transaction(
            flow,
            reference=reference,
            payment_method_id=method.id,
            **values,
        )
