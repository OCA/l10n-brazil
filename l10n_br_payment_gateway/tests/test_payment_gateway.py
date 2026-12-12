# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date

from odoo.tests import tagged
from odoo.tools import is_html_empty

from odoo.addons.payment.tests.common import PaymentCommon

from ..utils import detect_brand, digits, redact


@tagged("post_install", "-at_install")
class TestPaymentGateway(PaymentCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.payer = cls.env["res.partner"].create(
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
                "state_id": cls.env.ref("base.state_br_sp").id,
                "country_id": cls.env.ref("base.br").id,
            }
        )

    def test_payer_data(self):
        data = self.payer._l10n_br_payment_payer_data()
        self.assertEqual(data["document"], "12345678909")
        self.assertEqual(data["document_type"], "CPF")
        self.assertEqual(
            data["phone"],
            {"country_code": "55", "area_code": "11", "number": "987654321"},
        )
        self.assertEqual(data["address"]["street"], "Rua das Flores")
        self.assertEqual(data["address"]["number"], "100")
        self.assertEqual(data["address"]["zip"], "01001000")
        self.assertEqual(data["address"]["state"], "SP")
        company = self.env["res.partner"].create(
            {"name": "ACME", "vat": "11.222.333/0001-81", "is_company": True}
        )
        contact = self.env["res.partner"].create(
            {"name": "John", "parent_id": company.id, "phone": "1133334444"}
        )
        data = contact._l10n_br_payment_payer_data()
        self.assertEqual(data["document"], "11222333000181")
        self.assertEqual(data["document_type"], "CNPJ")
        self.assertEqual(data["phone"]["area_code"], "11")
        self.assertEqual(data["address"]["number"], "S/N")

    def test_redact(self):
        payload = {
            "amount": 1000,
            "card": {"number": "4111111111111111", "cvv": "123", "holder": "MARIA"},
            "customer": [{"tax_id": "12345678909", "email": "maria@example.com"}],
            "token": "abc",
            "creditCard": {"ccv": "321", "creditCardToken": "tok_123456"},
            "card_getnet": {"cardholder_name": "MARIA", "expiration_month": "12"},
            "customer_getnet": {"document_number": "12345678909", "phone_number": "11"},
            "creditCardHolderInfo": {"postalCode": "01001000", "mobilePhone": "11999"},
        }
        clean = redact(payload)
        self.assertEqual(clean["amount"], 1000)
        self.assertEqual(clean["card"]["number"], "***1111")
        self.assertEqual(clean["card"]["cvv"], "***")
        self.assertEqual(clean["card"]["holder"], "***")
        self.assertEqual(clean["customer"][0]["tax_id"], "***")
        self.assertEqual(clean["token"], "***")
        self.assertEqual(clean["creditCard"]["ccv"], "***")
        self.assertEqual(clean["card_getnet"]["cardholder_name"], "***")
        self.assertEqual(clean["card_getnet"]["expiration_month"], "***")
        self.assertEqual(clean["customer_getnet"]["document_number"], "***")
        self.assertEqual(clean["customer_getnet"]["phone_number"], "***")
        self.assertEqual(clean["creditCard"]["creditCardToken"], "***3456")
        self.assertEqual(clean["creditCardHolderInfo"]["postalCode"], "***")
        self.assertEqual(clean["creditCardHolderInfo"]["mobilePhone"], "***")
        self.assertEqual(payload["card"]["cvv"], "123")
        self.assertEqual(digits("01001-000"), "01001000")

    def test_pix_and_boleto_on_the_status_page(self):
        tx = self._create_transaction("redirect", partner_id=self.payer.id)
        self.assertEqual(tx._l10n_br_payment_payer_data()["document"], "12345678909")
        self.assertEqual(tx._l10n_br_payment_amount_cents(), round(tx.amount * 100))
        tx._l10n_br_set_pix("00020126PIXCODE", txid="TX123", expiration="2026-12-01")
        tx._l10n_br_set_boleto(
            "23793381286000000000300000000400184340000011000",
            barcode="23791843400000110003381260000000000000000000",
            our_number="123",
            pdf=b"%PDF-1.4",
        )
        self.assertTrue(tx.is_boleto_payment)
        self.assertEqual(tx.txid, "TX123")
        self.assertEqual(tx.due_date, date(2026, 12, 1))
        self.assertEqual(tx.pix_valid_until, date(2026, 12, 1))
        self.assertTrue(tx.boleto_pdf)
        self.assertFalse(tx._l10n_br_shows_payment_instructions())
        tx._set_pending()
        self.assertTrue(tx._l10n_br_shows_payment_instructions())
        html = str(
            self.env["ir.qweb"]._render(
                "payment.state_header",
                {"tx": tx, "is_processing": False, "is_html_empty": is_html_empty},
            )
        )
        self.assertIn("o_l10n_br_payment_instructions", html)
        self.assertIn("00020126PIXCODE", html)
        self.assertIn("23793381286000000000300000000400184340000011000", html)

    def test_detect_brand(self):
        self.assertEqual(detect_brand("544828"), "mastercard")
        self.assertEqual(detect_brand("4235 6477 2802 5682"), "visa")
        self.assertEqual(detect_brand(636368), "elo")
        self.assertEqual(detect_brand("606282"), "hipercard")
        self.assertEqual(detect_brand("376449"), "amex")
        self.assertEqual(detect_brand("301234"), "diners")
        self.assertEqual(detect_brand("999999"), "")
        self.assertEqual(detect_brand(None), "")

    def test_pix_keeps_the_due_date_of_an_installment(self):
        tx = self._create_transaction("redirect", partner_id=self.payer.id)
        tx.due_date = date(2026, 12, 20)
        tx._l10n_br_set_pix("00020126PIXCODE", expiration="2026-12-02T23:59:59")
        self.assertEqual(tx.due_date, date(2026, 12, 20))
        self.assertEqual(tx.pix_valid_until, date(2026, 12, 2))
        tx._set_pending()
        html = str(
            self.env["ir.qweb"]._render(
                "payment.state_header",
                {"tx": tx, "is_processing": False, "is_html_empty": is_html_empty},
            )
        )
        self.assertIn("Pix code valid until", html)
        # Without an expiration the due date stays as it is.
        tx._l10n_br_set_pix("00020126PIXCODE2")
        self.assertEqual(tx.due_date, date(2026, 12, 20))
        self.assertFalse(tx.pix_valid_until)
