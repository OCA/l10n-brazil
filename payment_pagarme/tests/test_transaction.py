# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date, timedelta
from unittest.mock import patch

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.payment.tests.common import PaymentCommon  # noqa: F401

from .common import FETCH_PDF, PagarmeCommon, boleto_charge, order, pix_charge


@tagged("post_install", "-at_install")
class TestPayload(PagarmeCommon):
    def test_kind_of_the_payment_method(self):
        self.assertEqual(self._tx("card")._pagarme_get_kind(), "credit_card")
        self.assertEqual(
            self._tx("visa", reference="v")._pagarme_get_kind(), "credit_card"
        )
        self.assertEqual(self._tx("pix", "redirect")._pagarme_get_kind(), "pix")
        self.assertEqual(self._tx("boleto", "redirect")._pagarme_get_kind(), "boleto")

    def test_customer_and_billing_address(self):
        tx = self._tx("card")
        customer = tx._pagarme_prepare_customer()
        self.assertEqual(customer["document"], "12345678909")
        self.assertEqual(customer["type"], "individual")
        self.assertEqual(customer["document_type"], "CPF")
        self.assertEqual(
            customer["phones"]["mobile_phone"],
            {"country_code": "55", "area_code": "11", "number": "987654321"},
        )
        self.assertEqual(customer["address"]["line_1"], "100, Rua das Flores, Centro")
        self.assertEqual(customer["address"]["zip_code"], "01001000")
        self.assertEqual(customer["address"]["state"], "SP")

    def test_customer_without_document_nor_phone(self):
        partner = self.env["res.partner"].create({"name": "No data"})
        tx = self._tx("card", partner_id=partner.id)
        customer = tx._pagarme_prepare_customer()
        self.assertNotIn("document", customer)
        self.assertNotIn("phones", customer)

    def test_company_customer(self):
        partner = self.env["res.partner"].create(
            {"name": "ACME", "vat": "11.222.333/0001-81", "is_company": True}
        )
        customer = self._tx("card", partner_id=partner.id)._pagarme_prepare_customer()
        self.assertEqual(customer["type"], "company")

    def test_items_without_interest(self):
        items = self._tx("card")._pagarme_prepare_items()
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["amount"], 100000)

    def test_items_with_interest_of_the_payer(self):
        tx = self._tx(
            "card",
            installments=6,
            installment_interest_amount=80.0,
            installment_interest_bearer="customer",
        )
        items = tx._pagarme_prepare_items()
        self.assertEqual([item["amount"] for item in items], [100000, 8000])
        self.assertEqual(sum(item["amount"] for item in items), 108000)

    def test_items_with_interest_of_the_company(self):
        tx = self._tx(
            "card",
            installments=6,
            installment_interest_amount=80.0,
            installment_interest_bearer="company",
        )
        self.assertEqual(len(tx._pagarme_prepare_items()), 1)

    def test_card_payload_in_installments(self):
        tx = self._tx(
            "card",
            installments=6,
            installment_interest_amount=80.0,
            installment_interest_bearer="customer",
        )
        payload = tx._pagarme_prepare_order_payload("token_abc")
        credit_card = payload["payments"][0]["credit_card"]
        self.assertEqual(payload["code"], tx.reference)
        self.assertEqual(credit_card["installments"], 6)
        self.assertEqual(credit_card["card_token"], "token_abc")
        self.assertEqual(credit_card["operation_type"], "auth_and_capture")
        self.assertEqual(credit_card["card"]["billing_address"]["country"], "BR")
        self.assertNotIn("authentication", credit_card)
        self.assertNotIn("statement_descriptor", credit_card)

    def test_card_payload_single_installment_manual_capture(self):
        self.provider.write(
            {"capture_manually": True, "pagarme_statement_descriptor": "MYSHOP"}
        )
        tx = self._tx("card")
        credit_card = tx._pagarme_prepare_order_payload("token_abc")["payments"][0][
            "credit_card"
        ]
        self.assertEqual(credit_card["installments"], 1)
        self.assertEqual(credit_card["operation_type"], "auth_only")
        self.assertEqual(credit_card["statement_descriptor"], "MYSHOP")

    def test_card_without_token(self):
        with self.assertRaisesRegex(ValidationError, "token is missing"):
            self._tx("card")._pagarme_prepare_order_payload()

    def test_pix_payload(self):
        self.provider.pagarme_pix_expiration = 600
        payment = self._tx("pix", "redirect")._pagarme_prepare_order_payload()[
            "payments"
        ][0]
        self.assertEqual(payment["payment_method"], "pix")
        self.assertEqual(payment["pix"]["expires_in"], 600)

    def test_boleto_payload(self):
        self.provider.pagarme_boleto_days = 5
        tx = self._tx(
            "boleto",
            "redirect",
            boleto_instructions="Do not receive after the due date",
            boleto_interest=1.0,
            boleto_penalty=2.0,
        )
        boleto = tx._pagarme_prepare_order_payload()["payments"][0]["boleto"]
        due = fields.Date.context_today(tx) + timedelta(days=5)
        self.assertEqual(boleto["due_at"], f"{due.isoformat()}T00:00:00Z")
        self.assertEqual(boleto["instructions"], "Do not receive after the due date")
        self.assertEqual(
            boleto["interest"], {"days": 1, "type": "percentage", "amount": 1.0}
        )
        self.assertEqual(boleto["fine"]["amount"], 2.0)

    def test_boleto_due_date_never_in_the_past(self):
        tx = self._tx("boleto", "redirect", due_date=date.today() - timedelta(days=9))
        boleto = tx._pagarme_prepare_boleto_payment()["boleto"]
        today = fields.Date.context_today(tx)
        self.assertTrue(boleto["due_at"].startswith(today.isoformat()))


@tagged("post_install", "-at_install")
class TestProcessingValues(PagarmeCommon):
    def test_card_values_without_3ds(self):
        tx = self._tx("card")
        values = tx._get_processing_values()
        self.assertTrue(values["access_token"])
        self.assertNotIn("tds_order", values)

    def test_card_values_with_3ds(self):
        self.provider.pagarme_3ds = "on"
        tx = self._tx("card")
        values = tx._get_processing_values()
        order_3ds = values["tds_order"]
        self.assertEqual(order_3ds["payments"][0]["amount"], 100000)
        self.assertEqual(order_3ds["customer"]["document"], "12345678909")
        self.assertEqual(
            order_3ds["payments"][0]["credit_card"]["card"]["billing_address"]["state"],
            "SP",
        )
        self.assertEqual(
            set(tx._get_specific_secret_keys()), {"access_token", "tds_order"}
        )

    def test_other_providers_are_untouched(self):
        tx = self._create_transaction("redirect", provider_id=self.dummy_provider.id)
        self.assertNotIn("access_token", tx._get_specific_processing_values({}))
        self.assertFalse({"access_token"} & set(tx._get_specific_secret_keys()))
        self.assertEqual(tx._get_specific_rendering_values({}), {})


@tagged("post_install", "-at_install")
class TestPixAndBoleto(PagarmeCommon):
    def test_pix_at_the_checkout(self):
        tx = self._tx("pix", "redirect")
        with self._mock(order(pix_charge(100000))) as request:
            values = tx._get_processing_values()
        self.assertIn("/payment/status", values["redirect_form_html"])
        self.assertEqual(request.call_args[0][0], "orders")
        self.assertEqual(tx.state, "pending")
        self.assertEqual(tx.pagarme_order_id, "or_1")
        self.assertEqual(tx.provider_reference, "ch_pix1")
        self.assertTrue(tx.pix_copia_cola.startswith("00020101"))
        self.assertEqual(tx.due_date, date(2026, 12, 20))
        self.assertTrue(tx._l10n_br_shows_payment_instructions())

    def test_boleto_at_the_checkout(self):
        tx = self._tx("boleto", "redirect")
        with (
            self._mock(order(boleto_charge(100000))),
            patch(FETCH_PDF, return_value=b"%PDF-1.4") as fetch,
        ):
            tx._get_processing_values()
        fetch.assert_called_once()
        self.assertEqual(tx.state, "pending")
        self.assertEqual(
            tx.digitable_line, "34191.75462 24615.781234 41234.510000 3 83840000003090"
        )
        self.assertEqual(tx.barcode, "34193838400000030901754624615781234123451000")
        self.assertEqual(tx.our_number, "46246157")
        self.assertEqual(tx.due_date, date(2026, 12, 20))
        self.assertTrue(tx.boleto_pdf)
        self.assertTrue(tx.is_boleto_payment)

    def test_boleto_without_pdf(self):
        tx = self._tx("boleto", "redirect")
        with (
            self._mock(order(boleto_charge(100000))),
            patch(FETCH_PDF, return_value=None),
        ):
            tx._get_processing_values()
        self.assertFalse(tx.boleto_pdf)
        self.assertTrue(tx.digitable_line)

    def test_barcode_of_other_lines(self):
        self.assertIsNone(
            self.env["payment.transaction"]._pagarme_barcode_from_line("1234 5678")
        )
        self.assertIsNone(
            self.env["payment.transaction"]._pagarme_barcode_from_line(None)
        )

    def test_api_error_puts_the_transaction_in_error(self):
        tx = self._tx("pix", "redirect")
        with patch(
            "odoo.addons.payment_pagarme.models.payment_provider.PaymentProvider._pagarme_make_request",
            side_effect=ValidationError("Pagar.me: invalid document"),
        ):
            values = tx._get_processing_values()
        self.assertIn("/payment/status", values["redirect_form_html"])
        self.assertEqual(tx.state, "error")
        self.assertIn("invalid document", tx.state_message)

    def test_payment_confirmed_afterwards(self):
        tx = self._tx("boleto", "redirect")
        with (
            self._mock(order(boleto_charge(100000))),
            patch(FETCH_PDF, return_value=None),
        ):
            tx._get_processing_values()
        with (
            self._mock(order(boleto_charge(100000, status="paid"))),
            patch(FETCH_PDF, return_value=None),
        ):
            tx._pagarme_refresh()
        self.assertEqual(tx.state, "done")
        # Seen twice: the second one changes nothing.
        with (
            self._mock(order(boleto_charge(100000, status="paid"))),
            patch(FETCH_PDF, return_value=None),
        ):
            tx._pagarme_refresh()
        self.assertEqual(tx.state, "done")

    def test_order_is_not_issued_twice(self):
        tx = self._tx("pix", "redirect")
        with self._mock(order(pix_charge(100000))) as request:
            tx._pagarme_create_order()
            tx._pagarme_create_order()
        self.assertEqual(
            [call[0][0] for call in request.call_args_list],
            ["orders", "orders/or_1"],
        )

    def test_order_without_charge(self):
        tx = self._tx("pix", "redirect")
        with self._mock({"id": "or_9", "status": "failed", "charges": []}):
            tx._pagarme_create_order()
        self.assertEqual(tx.state, "error")
        tx = self._tx("pix", "redirect", reference="other")
        with self._mock({"id": "or_8", "status": "canceled", "charges": []}):
            tx._pagarme_create_order()
        self.assertEqual(tx.state, "cancel")
        tx = self._tx("pix", "redirect", reference="third")
        with self._mock({"id": "or_7", "status": "pending", "charges": []}):
            with self.assertRaisesRegex(ValidationError, "no charge"):
                tx._pagarme_create_order()

    def test_notification_finds_no_transaction(self):
        with self.assertRaisesRegex(ValidationError, "No transaction"):
            self.env["payment.transaction"]._handle_notification_data(
                "pagarme", {"order": {"id": "or_unknown"}}
            )
        self.assertFalse(
            self.env["payment.transaction"]._get_tx_from_notification_data("none", {})
        )
