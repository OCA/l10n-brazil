# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import PAYMENT_ID, REQUEST, CieloCommon, sale_response, void_response

LOGGER = "odoo.addons.payment_cielo.models.payment_transaction"


@tagged("post_install", "-at_install")
class TestCard(CieloCommon):
    # === Request === #

    def test_single_installment_sale(self):
        tx = self._tx()
        request = self._sale(tx)
        self.assertEqual(request.call_args.args[0], "/1/sales")
        payload = self._sent(request)
        payment = payload["Payment"]
        self.assertEqual(payment["Type"], "CreditCard")
        self.assertEqual(payment["Amount"], 100000)
        self.assertEqual(payment["Installments"], 1)
        self.assertNotIn("Interest", payment)
        self.assertTrue(payment["Capture"])
        self.assertEqual(payment["CreditCard"]["Brand"], "Visa")
        self.assertEqual(payment["CreditCard"]["CardNumber"], "4551870000000181")
        self.assertEqual(payment["CreditCard"]["ExpirationDate"], "12/2030")
        self.assertEqual(payload["Customer"]["Identity"], "12345678909")
        self.assertEqual(payload["Customer"]["IdentityType"], "CPF")
        self.assertRegex(payload["MerchantOrderId"], r"^[A-Za-z0-9]+$")
        self.assertEqual(tx.state, "done")

    def test_soft_descriptor(self):
        self.cielo.cielo_soft_descriptor = "A very long store name"
        request = self._sale(self._tx())
        self.assertEqual(
            self._sent(request)["Payment"]["SoftDescriptor"], "A very long s"
        )

    def test_manual_capture_authorizes_only(self):
        self.cielo.capture_manually = True
        tx = self._tx()
        request = self._sale(tx, sale_response(status=1))
        self.assertFalse(self._sent(request)["Payment"]["Capture"])
        self.assertEqual(tx.state, "authorized")

    def test_merchant_order_id_is_short_and_unique(self):
        tx = self._tx(reference="INV/2026/00001-1")
        self.assertEqual(tx._cielo_merchant_order_id(), "INV2026000011")
        tx.reference = "A-VERY-LONG-REFERENCE-OF-AN-INVOICE-IN-A-PORTAL"
        order_id = tx._cielo_merchant_order_id()
        self.assertEqual(len(order_id), 25)
        self.assertTrue(order_id.endswith(f"X{tx.id}"))

    def test_expiration_date(self):
        fmt = self.env["payment.transaction"]._cielo_format_expiration_date
        self.assertEqual(fmt("01/30"), "01/2030")
        self.assertEqual(fmt("01 / 2031"), "01/2031")
        for wrong in ("", "13/30", "123", "0"):
            with self.assertRaises(ValidationError):
                fmt(wrong)

    def test_card_is_required(self):
        tx = self._tx()
        with self.assertRaises(ValidationError):
            tx._cielo_prepare_card_payload()
        self.card_data["card_number"] = "9999"
        with self.assertRaises(ValidationError):
            tx._cielo_prepare_card_payload(self.card_data)

    # === Installments === #

    def test_interest_paid_by_the_customer_goes_by_the_issuer(self):
        tx = self._tx(
            installments=6,
            installment_interest_amount=50.0,
            installment_interest_bearer="customer",
        )
        self.assertEqual(tx.amount_charged, 1050.0)
        request = self._sale(tx)
        payment = self._sent(request)["Payment"]
        self.assertEqual(payment["Installments"], 6)
        self.assertEqual(payment["Interest"], "ByIssuer")
        # Cielo gets the amount without the interest: the issuer charges it.
        self.assertEqual(payment["Amount"], 100000)

    def test_interest_charged_by_the_provider_goes_by_the_issuer(self):
        tx = self._tx(
            installments=3,
            installment_interest_amount=20.0,
            installment_interest_bearer="customer",
            installment_interest_charged_by="provider",
        )
        self.assertEqual(tx._cielo_installment_payload()["Interest"], "ByIssuer")

    def test_interest_of_the_company_goes_by_the_merchant(self):
        tx = self._tx(
            installments=6,
            installment_interest_amount=50.0,
            installment_interest_bearer="company",
        )
        payment = self._sent(self._sale(tx))["Payment"]
        self.assertEqual(payment["Interest"], "ByMerchant")
        self.assertEqual(payment["Amount"], 100000)

    def test_interest_free_goes_by_the_merchant(self):
        tx = self._tx(installments=3)
        self.assertEqual(
            tx._cielo_installment_payload(),
            {"Installments": 3, "Interest": "ByMerchant"},
        )

    def test_surcharge_of_the_merchant_goes_by_the_merchant(self):
        tx = self._tx(
            amount=1050.0,
            installments=6,
            installment_interest_amount=50.0,
            installment_interest_bearer="customer",
            installment_interest_charged_by="merchant",
        )
        self.assertEqual(tx.amount_charged, 1050.0)
        payment = self._sent(self._sale(tx))["Payment"]
        self.assertEqual(payment["Interest"], "ByMerchant")
        self.assertEqual(payment["Amount"], 105000)

    def test_brands_without_installments(self):
        tx = self._tx(installments=3)
        for number in ("30569309025904", "6011111111111117", "3530111333300000"):
            self.card_data["card_number"] = number
            with self.assertRaises(ValidationError):
                tx._cielo_prepare_card_payload(self.card_data)
        # In a single installment they are fine.
        self.card_data["card_number"] = "30569309025904"
        self._tx()._cielo_prepare_card_payload(self.card_data)

    # === Response === #

    def test_response_is_recorded(self):
        tx = self._tx(installments=3)
        self._sale(tx, sale_response(Installments=3))
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.provider_reference, PAYMENT_ID)
        self.assertEqual(tx.acquirer_reference, "4510712")
        self.assertEqual(tx.authorization_code, "693066")
        self.assertEqual(tx.card_brand_id, self.env.ref("payment.payment_method_visa"))
        self.assertEqual(tx.installments, 3)

    @mute_logger(LOGGER)
    def test_response_with_other_installments_and_amount(self):
        tx = self._tx(installments=3)
        self._sale(tx, sale_response(Installments=2, Amount=1))
        self.assertEqual(tx.installments, 2)

    @mute_logger(LOGGER)
    def test_denied_payment(self):
        tx = self._tx()
        self._sale(tx, sale_response(status=3, ReturnMessage="Not Authorized"))
        self.assertEqual(tx.state, "error")
        self.assertIn("Not Authorized", tx.state_message)

    def test_pending_payment(self):
        tx = self._tx()
        self._sale(tx, sale_response(status=12))
        self.assertEqual(tx.state, "pending")

    @mute_logger(LOGGER)
    def test_authorized_but_not_captured(self):
        tx = self._tx()
        self._sale(tx, sale_response(status=1))
        self.assertEqual(tx.state, "error")

    @mute_logger(LOGGER)
    def test_unknown_status(self):
        tx = self._tx()
        self._sale(tx, sale_response(status=99))
        self.assertEqual(tx.state, "error")
        with self.assertRaises(ValidationError):
            tx._process_notification_data({"response": {"ReturnCode": "0"}})

    def test_voided_payment_is_canceled(self):
        tx = self._tx()
        self._sale(tx, sale_response(status=12))
        tx._handle_notification_data("cielo", {"response": sale_response(status=10)})
        self.assertEqual(tx.state, "cancel")

    def test_refunded_payment_stays_done(self):
        tx = self._tx()
        self._sale(tx)
        tx._handle_notification_data("cielo", {"response": sale_response(status=11)})
        self.assertEqual(tx.state, "done")

    # === Tokens === #

    def test_tokenization(self):
        tx = self._tx(tokenize=True)
        response = sale_response()
        response["Payment"]["CreditCard"]["CardToken"] = (
            "db62dc71-d07b-4745-9969-42697b988ccb"
        )
        request = self._sale(tx, response)
        self.assertTrue(self._sent(request)["Payment"]["CreditCard"]["SaveCard"])
        token = tx.token_id
        self.assertTrue(token)
        self.assertEqual(token.provider_ref, "db62dc71-d07b-4745-9969-42697b988ccb")
        self.assertEqual(token.cielo_card_brand, "Visa")
        self.assertEqual(token.payment_details, "0181")
        self.assertFalse(tx.tokenize)

    @mute_logger(LOGGER)
    def test_tokenization_without_token_in_the_response(self):
        tx = self._tx(tokenize=True)
        self._sale(tx)
        self.assertFalse(tx.token_id)

    def test_payment_with_token(self):
        token = self._create_token(provider_ref="db62dc71", cielo_card_brand="Master")
        tx = self._tx("token", token_id=token.id, operation="online_token")
        with patch(REQUEST, return_value=sale_response()) as request:
            tx._send_payment_request()
        credit_card = self._sent(request)["Payment"]["CreditCard"]
        self.assertEqual(credit_card, {"CardToken": "db62dc71", "Brand": "Master"})
        self.assertEqual(tx.state, "done")

    def test_payment_with_token_needs_a_token(self):
        tx = self._tx("token", operation="online_token")
        with self.assertRaises(UserError):
            tx._send_payment_request()

    @mute_logger(LOGGER)
    def test_validation_authorizes_and_voids(self):
        tx = self._tx(operation="validation", amount=1.0, tokenize=True)
        responses = [sale_response(status=1), void_response()]
        with patch(REQUEST, side_effect=responses) as request:
            content = tx._cielo_create_sale(card_data=self.card_data)
            tx._handle_notification_data("cielo", {"response": content})
        self.assertFalse(self._sent(request)["Payment"]["Capture"])
        self.assertEqual(
            request.call_args_list[1].args[0], f"/1/sales/{PAYMENT_ID}/void"
        )
        self.assertEqual(tx.state, "done")

    # === Capture, void and refund === #

    def _authorized(self):
        self.cielo.capture_manually = True
        tx = self._tx()
        self._sale(tx, sale_response(status=1))
        return tx

    def test_capture(self):
        tx = self._authorized()
        with patch(REQUEST, return_value=void_response(2, "6")) as request:
            tx._send_capture_request()
        self.assertEqual(
            request.call_args.args[0], f"/1/sales/{PAYMENT_ID}/capture?amount=100000"
        )
        self.assertEqual(request.call_args.kwargs["method"], "PUT")
        self.assertEqual(tx.state, "done")

    def test_void(self):
        tx = self._authorized()
        with patch(REQUEST, return_value=void_response()) as request:
            tx._send_void_request()
        self.assertEqual(request.call_args.args[0], f"/1/sales/{PAYMENT_ID}/void")
        self.assertEqual(tx.state, "cancel")

    def test_partial_refund(self):
        tx = self._tx()
        self._sale(tx)
        with patch(REQUEST, return_value=void_response(11, "0")) as request:
            refund = tx._send_refund_request(amount_to_refund=250.0)
        self.assertEqual(
            request.call_args.args[0], f"/1/sales/{PAYMENT_ID}/void?amount=25000"
        )
        self.assertEqual(refund.state, "done")
        self.assertEqual(refund.amount, -250.0)
        self.assertEqual(refund.source_transaction_id, tx)
        self.assertEqual(tx.state, "done")

    @mute_logger(LOGGER)
    def test_refund_refused(self):
        tx = self._tx()
        self._sale(tx)
        with patch(REQUEST, return_value=void_response(2, "41")):
            refund = tx._send_refund_request()
        self.assertEqual(refund.state, "error")

    def test_requests_of_other_providers_are_left_alone(self):
        tx = self._create_transaction(
            "redirect",
            provider_id=self.dummy_provider.id,
            payment_method_id=self.env.ref("payment.payment_method_unknown").id,
            currency_id=self.currency_euro.id,
            reference="OTHER-1",
        )
        with patch(REQUEST) as request:
            tx._send_void_request()
            tx._send_capture_request()
            tx._process_notification_data({})
        request.assert_not_called()

    # === Notification lookup === #

    def test_transaction_lookup(self):
        tx = self._tx()
        Transaction = self.env["payment.transaction"]
        self.assertEqual(
            Transaction._get_tx_from_notification_data(
                "cielo", {"reference": tx.reference}
            ),
            tx,
        )
        tx.provider_reference = PAYMENT_ID
        self.assertEqual(
            Transaction._get_tx_from_notification_data(
                "cielo", {"payment_id": PAYMENT_ID}
            ),
            tx,
        )
        with self.assertRaises(ValidationError):
            Transaction._get_tx_from_notification_data("cielo", {})
        with self.assertRaises(ValidationError):
            Transaction._get_tx_from_notification_data("cielo", {"reference": "nope"})
        self.assertEqual(
            Transaction._get_tx_from_notification_data("none", {}), Transaction
        )
