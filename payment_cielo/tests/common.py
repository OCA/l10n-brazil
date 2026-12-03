# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo import Command

from odoo.addons.payment.tests.common import PaymentCommon

REQUEST = (
    "odoo.addons.payment_cielo.models.payment_provider.PaymentProvider."
    "_cielo_make_request"
)
ACCESS_TOKEN = "odoo.addons.payment.utils.generate_access_token"
PAYMENT_ID = "24bc8366-fc31-4d6c-8555-17049a836a07"
PIX_CODE = "00020101021226840014br.gov.bcb.pix2562qrcode.example.com/pix/v2/abc"
BARCODE = "00091628800000157000494250100000001200656560"


def sale_response(status=2, **payment):
    """The answer to the creation of a card sale, as in the Cielo documentation."""
    data = {
        "PaymentId": PAYMENT_ID,
        "Type": "CreditCard",
        "Amount": 100000,
        "Installments": 1,
        "Status": status,
        "ReturnCode": "6",
        "ReturnMessage": "Operation Successful",
        "Tid": "0719094510712",
        "ProofOfSale": "4510712",
        "AuthorizationCode": "693066",
        "CreditCard": {
            "CardNumber": "455187******0181",
            "Holder": "Maria Souza",
            "ExpirationDate": "12/2030",
            "Brand": "Visa",
        },
    }
    data.update(payment)
    return {"MerchantOrderId": "2014111701", "Payment": data}


def void_response(status=10, code="9"):
    return {
        "Status": status,
        "Tid": "0719094510712",
        "ProofOfSale": "4510712",
        "AuthorizationCode": "693066",
        "ReturnCode": code,
        "ReturnMessage": "Operation Successful",
    }


def pix_response(status=12):
    return {
        "MerchantOrderId": "123456789",
        "Payment": {
            "PaymentId": PAYMENT_ID,
            "Type": "Pix",
            "Provider": "Cielo2",
            "Status": status,
            "QrCode": {"Expiration": 86400},
            "QrCodeString": PIX_CODE,
            "QrCodeBase64Image": "iVBg3",
            "ReturnCode": "0",
            "ReturnMessage": "QRCode gerado com sucesso",
        },
    }


def boleto_response(
    status=1, digitable_line="00090.49420 50100.000004 12006.565605 1 62880000015700"
):
    payment = {
        "PaymentId": PAYMENT_ID,
        "Type": "Boleto",
        "Status": status,
        "Url": "https://transactionsandbox.pagador.com.br/post/pagador/reenvia.asp/x",
        "Number": "1000000012-8",
        "BarCodeNumber": BARCODE,
        "ExpirationDate": "2035-12-31",
        "ReturnMessage": "Boleto generated",
    }
    if digitable_line:
        payment["DigitableLine"] = digitable_line
    return {"MerchantOrderId": "2017051001", "Payment": payment}


class CieloCommon(PaymentCommon):
    n_tx = 0

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.currency_brl = cls._prepare_currency("BRL")
        cls.cielo = cls._prepare_provider(
            "cielo",
            update_values={
                "cielo_merchant_id": "8937bd5b-9796-494d-9fe5-f76b3e4da633",
                "cielo_merchant_key": "XKGHUBSBKIRXKAVPSKWLVXYCLVJUGTNZLIHPUSYV",
                "is_published": True,
                "available_currency_ids": [Command.set(cls.currency_brl.ids)],
            },
        )
        for code in ("card", "visa", "pix", "boleto"):
            cls.env.ref(f"payment.payment_method_{code}").active = True
        cls.provider = cls.cielo
        cls.card = cls.env.ref("payment.payment_method_card")
        cls.pix = cls.env.ref("payment.payment_method_pix")
        cls.boleto = cls.env.ref("payment.payment_method_boleto")
        cls.payment_method = cls.card
        cls.payment_method_id = cls.card.id
        cls.currency = cls.currency_brl
        cls.amount = 1000.0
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
        self.card_data = {
            "card_number": "4551 8700 0000 0181",
            "card_holder": "MARIA SOUZA",
            "card_expiry": "12/30",
            "card_verification_code": "123",
        }

    def _processing_values(self, tx):
        """The processing values of `tx`: the access token needs a request."""
        with patch(ACCESS_TOKEN, return_value="access-token"):
            return tx._get_processing_values()

    def _tx(self, flow="direct", **values):
        CieloCommon.n_tx += 1
        values.setdefault("reference", f"CIELO-TEST-{CieloCommon.n_tx}")
        return self._create_transaction(flow, **values)

    def _sale(self, tx, response=None, **kwargs):
        """Send the card sale of `tx` to a Cielo that answers `response`.

        :return: The mock of the request to Cielo.
        """
        if response is None:
            response = sale_response(
                Installments=tx.installments, Amount=tx._cielo_amount_cents()
            )
        with patch(REQUEST, return_value=response) as request:
            content = tx._cielo_create_sale(card_data=self.card_data, **kwargs)
            tx._handle_notification_data("cielo", {"response": content})
        return request

    @staticmethod
    def _sent(request, index=0):
        """The payload of the call `index` to the Cielo API."""
        return request.call_args_list[index].args[1]
