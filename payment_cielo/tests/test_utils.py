# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase, tagged

from .. import const
from ..utils import (
    alphanumeric,
    digitable_line_from_barcode,
    only_letters,
    redact_payload,
)
from .common import BARCODE


@tagged("post_install", "-at_install")
class TestUtils(TransactionCase):
    def test_redact_payload(self):
        payload = {
            "MerchantOrderId": "2014111701",
            "Customer": {
                "Name": "Maria",
                "Identity": "12345678909",
                "Email": "maria@example.com",
                "Billing": {"Street": "Rua das Flores"},
            },
            "Payment": {
                "Amount": 100,
                "CreditCard": {
                    "CardNumber": "4551870000000181",
                    "Holder": "MARIA SOUZA",
                    "ExpirationDate": "12/2030",
                    "SecurityCode": "123",
                    "CardToken": "0a1b2c3d4e5f",
                },
                "ExternalAuthentication": {"Cavv": "AAABB2gHA1B5", "Eci": "5"},
                "QrCodeString": "00020101",
            },
            "items": [{"SecurityCode": "999"}],
        }
        clean = redact_payload(payload)
        card = clean["Payment"]["CreditCard"]
        self.assertEqual(card["CardNumber"], "***0181")
        self.assertEqual(card["CardToken"], "***4e5f")
        for key in ("Holder", "ExpirationDate", "SecurityCode"):
            self.assertEqual(card[key], "***")
        self.assertEqual(clean["Payment"]["ExternalAuthentication"]["Cavv"], "***")
        self.assertEqual(clean["Payment"]["ExternalAuthentication"]["Eci"], "5")
        self.assertEqual(clean["Payment"]["QrCodeString"], "***")
        self.assertEqual(clean["Customer"]["Identity"], "***")
        self.assertEqual(clean["Customer"]["Email"], "***")
        self.assertEqual(clean["Customer"]["Billing"], "***")
        self.assertEqual(clean["items"][0]["SecurityCode"], "***")
        self.assertEqual(clean["Payment"]["Amount"], 100)
        # The payload itself is left alone.
        self.assertEqual(payload["Payment"]["CreditCard"]["SecurityCode"], "123")

    def test_names_and_order_ids(self):
        self.assertEqual(only_letters("Jose da Conceicao 2"), "Jose da Conceicao")
        self.assertEqual(
            only_letters("Jos\u00e9  D'EL-Rei", upper=True), "JOSE D'EL-REI"
        )
        self.assertEqual(only_letters(False), "")
        self.assertEqual(alphanumeric("S00001-1/2"), "S0000112")
        self.assertEqual(alphanumeric(False), "")

    def test_digitable_line_from_barcode(self):
        # The example of the Cielo documentation.
        self.assertEqual(
            digitable_line_from_barcode(BARCODE),
            "00090494205010000000412006565605162880000015700",
        )
        self.assertEqual(digitable_line_from_barcode("123"), "")

    def test_card_brand(self):
        self.assertEqual(const.get_card_brand("4111111111111111"), "Visa")
        self.assertEqual(const.get_card_brand("5555555555554444"), "Master")
        self.assertEqual(const.get_card_brand("378282246310005"), "Amex")
        self.assertEqual(const.get_card_brand("6362970000457013"), "Elo")
        self.assertEqual(const.get_card_brand("30569309025904"), "Diners")
        self.assertIsNone(const.get_card_brand("9999"))
        self.assertIsNone(const.get_card_brand(False))
