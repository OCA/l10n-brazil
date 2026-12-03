# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
from unittest.mock import MagicMock, patch

from odoo.addons.payment.tests.common import PaymentCommon

from .. import const

PROVIDER = "odoo.addons.payment_getnet.models.payment_provider.PaymentProvider"
REQUEST = f"{PROVIDER}._getnet_make_request"

CARD = {
    "number": "4012001037141112",
    "holder": "JOAO DA SILVA",
    "exp_month": "07",
    "exp_year": "2030",
    "cvv": "987",
    "brand": "visa",
}


def credit_response(**values):
    """Answer of /v1/payments/credit, as recorded in the sandbox (ramon/getnet-py)."""
    response = {
        "payment_id": "pay-1",
        "seller_id": "seller-1",
        "amount": 100000,
        "currency": "BRL",
        "order_id": "Test Transaction",
        "status": "APPROVED",
        "received_at": "2019-11-12T21:32:38.708Z",
        "credit": {
            "delayed": False,
            "authorization_code": "3263975321993160",
            "reason_code": "00",
            "reason_message": "transaction approved",
            "acquirer": "GETNET",
            "brand": "visa",
            "terminal_nsu": "019336",
            "acquirer_transaction_id": "000196242404",
            "transaction_id": "3263975321993160",
        },
    }
    response.update(values)
    return response


def denied_payload():
    """Answer 402 of a denied credit payment, as recorded in the sandbox."""
    return {
        "message": "Erro ao efetuar transacao de credito",
        "name": "CreditServiceError",
        "status_code": 402,
        "details": [
            {
                "status": "NOT APPROVED",
                "error_code": "PAYMENTS-011",
                "description": "Numero de parcelas excede limite",
                "description_detail": "CARTAO EXCEDEU O LIMITE PARA PARCELAMENTO",
                "payment_id": "pay-denied",
                "authorization_code": "2843793321993161",
                "terminal_nsu": "019258",
                "acquirer_transaction_id": "000196242394",
            }
        ],
    }


def pix_response(**values):
    """Answer of /v1/payments/qrcode/pix (official Magento module)."""
    response = {
        "payment_id": "pix-1",
        "status": "WAITING",
        "description": "O QR Code foi gerado com sucesso",
        "additional_data": {
            "transaction_id": "05001000000052195901000171942",
            "qr_code": "00020101021226870014br.gov.bcb.pix2565pix-h.santander",
            "creation_date_qrcode": "2026-11-29T16:30:26Z",
            "expiration_date_qrcode": "2026-11-29T17:00:26Z",
            "psp_code": "0033",
        },
    }
    response.update(values)
    return response


def boleto_response(**values):
    """Answer of /v1/payments/boleto, as recorded in the sandbox."""
    response = {
        "payment_id": "boleto-1",
        "seller_id": "seller-1",
        "amount": 100000,
        "currency": "BRL",
        "order_id": "Test Transaction",
        "status": "PENDING",
        "boleto": {
            "boleto_id": "102d1d45-14e6-41ba-b611-1704486a1699",
            "bank": "0033",
            "status_code": "1",
            "status_label": "EM ABERTO",
            "typeful_line": "03399.27550 02500.000001 00000.101014 4 80750000001000",
            "bar_code": "03394807500000010009275502500000000000010101",
            "issue_date": "12/11/2026",
            "expiration_date": "16/11/2026",
            "our_number": "0000000000001",
            "document_number": "044181342000120",
            "_links": [
                {
                    "href": "/v1/payments/boleto/boleto-1/pdf",
                    "rel": "boleto_pdf",
                    "type": "GET",
                },
                {
                    "href": "/v1/payments/boleto/boleto-1/html",
                    "rel": "boleto_html",
                    "type": "GET",
                },
            ],
        },
    }
    response.update(values)
    return response


def fake_http_response(status=200, body=None, content=None):
    """A `requests` response."""
    response = MagicMock()
    response.status_code = status
    if body is None:
        response.json.side_effect = ValueError("no JSON")
    else:
        response.json.return_value = body
    response.content = (
        content if content is not None else json.dumps(body or {}).encode()
    )
    return response


class FakeGatewayMixin:
    """Answers the requests to Getnet from a table, keeping the calls."""

    def _start_fake_gateway(self):
        self.calls = []
        self.responses = {
            const.TOKEN_PATH: {"number_token": "tok-123"},
            const.CREDIT_PATH: credit_response(),
            const.PIX_PATH: pix_response(),
            const.BOLETO_PATH: boleto_response(),
            "/v1/payments/boleto/boleto-1/pdf": fake_http_response(
                content=b"%PDF-1.4 boleto"
            ),
        }
        self.startPatcher(
            patch(REQUEST, autospec=True, side_effect=self._fake_getnet_request)
        )

    def _fake_getnet_request(
        self, provider, endpoint, payload=None, method="POST", headers=None, raw=False
    ):
        self.calls.append(
            {
                "endpoint": endpoint,
                "payload": payload,
                "method": method,
                "headers": headers,
            }
        )
        response = self.responses[endpoint]
        if isinstance(response, Exception):
            raise response
        return response

    def _calls_to(self, endpoint):
        return [call for call in self.calls if call["endpoint"] == endpoint]


def prepare_getnet_provider(env, **values):
    """The Getnet provider of the database, ready for the tests."""
    provider = env["payment.provider"].sudo().search([("code", "=", "getnet")], limit=1)
    provider.write(
        {
            "state": "test",
            "getnet_client_id": "client-1",
            "getnet_client_secret": "secret-1",
            "getnet_seller_id": "seller-1",
            **values,
        }
    )
    # A method can only be active once a provider that offers it is on.
    methods = (
        env["payment.method"]
        .sudo()
        .with_context(active_test=False)
        .search([("code", "in", list(const.DEFAULT_PAYMENT_METHOD_CODES))])
    )
    methods.write({"active": True})
    return provider


def create_brazilian_partner(env, **values):
    return env["res.partner"].create(
        {
            "name": "Maria Souza",
            "email": "maria@example.com",
            "vat": "123.456.789-09",
            "mobile": "+55 (11) 98765-4321",
            "street_name": "Rua das Flores",
            "street_number": "100",
            "street2": "Apto 12",
            "district": "Centro",
            "city": "Sao Paulo",
            "zip": "01001-000",
            "state_id": env.ref("base.state_br_sp").id,
            "country_id": env.ref("base.br").id,
            **values,
        }
    )


class GetnetBase(PaymentCommon):
    """The Getnet provider, a Brazilian payer and the card payment method."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.currency = cls._prepare_currency("BRL")
        cls.getnet = prepare_getnet_provider(cls.env)
        cls.provider = cls.getnet
        cls.payment_method = cls.env.ref("payment.payment_method_card")
        cls.payment_method_id = cls.payment_method.id
        cls.payment_method_code = cls.payment_method.code
        cls.pix_method = cls.env.ref("payment.payment_method_pix")
        cls.boleto_method = cls.env.ref("payment.payment_method_boleto")
        cls.partner = create_brazilian_partner(cls.env)
        cls.amount = 1000.0


class GetnetCommon(FakeGatewayMixin, GetnetBase):
    """The same, with the gateway answered from a table."""

    def setUp(self):
        super().setUp()
        self._start_fake_gateway()


ACCESS_TOKEN = "odoo.addons.payment.utils.generate_access_token"
