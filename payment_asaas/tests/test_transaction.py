# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from .common import CARD, DEVICE, AsaasCommon, payment_data

IP = "200.100.50.25"


@tagged("post_install", "-at_install")
class TestTransaction(AsaasCommon):
    def _tx(self, **values):
        return self._create_transaction("direct", **values)

    def _installments(self, count=12, interest=120.0, bearer="customer", **values):
        return self._tx(
            installments=count,
            installment_interest_amount=interest,
            installment_interest_bearer=bearer,
            **values,
        )

    def _pay(self, tx, card=None):
        return tx._asaas_send_card_payment(card or CARD, DEVICE, IP)

    # === single payment === #

    def test_card_payment_without_challenge(self):
        tx = self._tx()
        calls = self._api_for_payment()
        result = self._pay(tx)
        self.assertEqual(result, {"challenge_url": None, "error": None})
        self.assertEqual(calls[0][:2], ("GET", "/customers"))
        payload = calls[1][2]
        self.assertEqual(calls[1][:2], ("POST", "/payments"))
        self.assertEqual(payload["customer"], "cus_1")
        self.assertEqual(payload["billingType"], "CREDIT_CARD")
        self.assertEqual(payload["value"], 1200.0)
        self.assertNotIn("installmentCount", payload)
        self.assertNotIn("authorizeOnly", payload)
        self.assertEqual(payload["externalReference"], "ASAAS-TEST-1")
        self.assertEqual(payload["remoteIp"], IP)
        self.assertEqual(payload["creditCard"]["number"], "4111111111111111")
        self.assertEqual(payload["creditCard"]["expiryYear"], "2030")
        self.assertEqual(payload["creditCard"]["ccv"], "123")
        holder = payload["creditCardHolderInfo"]
        self.assertEqual(holder["cpfCnpj"], "12345678909")
        self.assertEqual(holder["postalCode"], "01001000")
        self.assertEqual(holder["addressNumber"], "100")
        self.assertEqual(holder["phone"], "11987654321")
        self.assertEqual(
            payload["threeDSecure"]["callbackUrl"],
            f"{self.provider.get_base_url()}/payment/asaas/return/ASAAS-TEST-1",
        )
        self.assertEqual(payload["deviceInfo"]["remoteIp"], IP)
        self.assertEqual(payload["deviceInfo"]["timeZoneOffset"], -3)
        self.assertNotIn("ignored", payload["deviceInfo"])
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.provider_reference, "pay_1")
        self.assertEqual(tx.card_brand_id.code, "visa")
        self.assertEqual(tx.asaas_net_value, 1160.5)
        self.assertEqual(tx.asaas_credit_date, fields.Date.to_date("2026-12-30"))
        self.assertEqual(
            tx.asaas_estimated_credit_date, fields.Date.to_date("2026-12-30")
        )
        self.assertFalse(tx.token_id)

    def test_nsu_and_authorization_are_recorded_when_they_come(self):
        tx = self._tx()
        card = {
            **payment_data()["creditCard"],
            "nsu": "123456",
            "authorizationCode": "A1",
        }
        self._api_for_payment(payment_data(creditCard=card))
        self._pay(tx)
        self.assertEqual(tx.acquirer_reference, "123456")
        self.assertEqual(tx.authorization_code, "A1")

    def test_without_3ds(self):
        self.provider.asaas_three_ds = False
        tx = self._tx()
        calls = self._api_for_payment()
        self._pay(tx)
        self.assertNotIn("threeDSecure", calls[1][2])
        self.assertNotIn("deviceInfo", calls[1][2])

    def test_unknown_customer_is_registered(self):
        tx = self._tx()
        calls = self._api_for_payment(
            extra={
                ("GET", "/customers"): {"data": []},
                ("POST", "/customers"): {"id": "cus_1"},
            }
        )
        self._pay(tx)
        self.assertEqual([c[:2] for c in calls][1], ("POST", "/customers"))
        self.assertEqual(tx.state, "done")

    def test_contact_data_is_required(self):
        self.partner.email = False
        tx = self._tx()
        calls = self._api_for_payment()
        with self.assertRaisesRegex(ValidationError, "e-mail"):
            self._pay(tx)
        self.assertFalse(calls)

    def test_card_data_is_checked(self):
        tx = self._tx()
        self._api_for_payment()
        with self.assertRaisesRegex(ValidationError, "incomplete"):
            self._pay(tx, card={"number": "4111", "holder": ""})
        with self.assertRaisesRegex(ValidationError, "incomplete"):
            self._pay(tx, card={**CARD, "expMonth": "13"})

    def test_two_digit_year(self):
        tx = self._tx()
        calls = self._api_for_payment()
        self._pay(tx, card={**CARD, "expYear": "30"})
        self.assertEqual(calls[1][2]["creditCard"]["expiryYear"], "2030")

    def test_device_info_is_cleaned(self):
        clean = self.env["payment.transaction"]._asaas_clean_device_info(
            {"colorDepth": "x", "screenWidth": "800", "language": "pt-BR"}
        )
        self.assertEqual(clean, {"screenWidth": 800, "language": "pt-BR"})
        self.assertEqual(
            self.env["payment.transaction"]._asaas_clean_device_info(None), {}
        )

    def test_sent_twice_is_refused(self):
        tx = self._tx()
        self._api_for_payment()
        self._pay(tx)
        with self.assertRaisesRegex(ValidationError, "already sent"):
            self._pay(tx)

    def test_gateway_error_ends_the_transaction(self):
        tx = self._tx()
        self._api_for_payment(
            extra={
                ("POST", "/payments"): ValidationError("Asaas: Declined by the issuer")
            }
        )
        result = self._pay(tx)
        self.assertEqual(result["error"], "Asaas: Declined by the issuer")
        self.assertEqual(tx.state, "error")
        self.assertIn("Declined", tx.state_message)

    # === installments === #

    def test_installments_with_interest_paid_by_the_customer(self):
        tx = self._installments()
        self.assertEqual(tx.amount_charged, 1320.0)
        calls = self._api_for_payment(payment_data(installment="inst-1", value=110.0))
        self._pay(tx)
        payload = calls[1][2]
        self.assertEqual(payload["installmentCount"], 12)
        self.assertEqual(payload["totalValue"], 1320.0)
        self.assertNotIn("value", payload)
        self.assertEqual(tx.asaas_installment_id, "inst-1")
        self.assertEqual(tx.provider_reference, "pay_1")

    def test_installments_with_interest_paid_by_the_company(self):
        tx = self._installments(count=6, interest=60.0, bearer="company")
        calls = self._api_for_payment(payment_data(installment="inst-1"))
        self._pay(tx)
        self.assertEqual(calls[1][2]["totalValue"], 1200.0)
        self.assertEqual(calls[1][2]["installmentCount"], 6)

    def test_installments_with_interest_charged_by_the_merchant(self):
        tx = self._installments(
            amount=1320.0, installment_interest_charged_by="merchant"
        )
        calls = self._api_for_payment(payment_data(installment="inst-1"))
        self._pay(tx)
        self.assertEqual(calls[1][2]["totalValue"], 1320.0)

    def test_installment_limit_of_the_brand(self):
        amex = {**CARD, "number": "378282246310005"}
        tx = self._installments(count=13, interest=0.0)
        self._api_for_payment(payment_data(installment="inst-1"))
        with self.assertRaisesRegex(ValidationError, "up to 12"):
            self._pay(tx, card=amex)
        self._pay(tx)  # Visa goes up to 21 installments.
        self.assertEqual(tx.state, "done")

    def test_manual_capture_not_with_installments(self):
        self.provider.capture_manually = True
        tx = self._installments(count=3, interest=0.0)
        self._api_for_payment()
        with self.assertRaisesRegex(ValidationError, "Manual capture"):
            self._pay(tx)

    # === 3D Secure === #

    def test_challenge_keeps_the_transaction_pending(self):
        tx = self._tx()
        url = "https://bank.example/3ds/challenge?token=abc"
        self._api_for_payment(
            payment_data(status="PENDING", threeDSecureChallengeUrl=url)
        )
        result = self._pay(tx)
        self.assertEqual(result["challenge_url"], url)
        self.assertEqual(tx.state, "pending")
        self._notify(tx, "PAYMENT_CONFIRMED")
        self.assertEqual(tx.state, "done")

    def test_challenge_failed(self):
        tx = self._tx()
        self._api_for_payment(
            payment_data(status="PENDING", threeDSecureChallengeUrl="https://b/c")
        )
        self._pay(tx)
        self._notify(
            tx,
            "PAYMENT_CREDIT_CARD_THREE_D_SECURE_CHALLENGE_FAILED",
            status="PENDING",
        )
        self.assertEqual(tx.state, "cancel")

    def test_capture_refused_and_risk_analysis(self):
        for event, state in (
            ("PAYMENT_CREDIT_CARD_CAPTURE_REFUSED", "error"),
            ("PAYMENT_REPROVED_BY_RISK_ANALYSIS", "error"),
            ("PAYMENT_DELETED", "cancel"),
        ):
            tx = self._tx(reference=f"ASAAS-{event}")
            tx.provider_reference = "pay_1"
            self._notify(tx, event, status="PENDING")
            self.assertEqual(tx.state, state, event)

    def test_deleted_payment_is_canceled_by_its_flag(self):
        tx = self._tx()
        self._notify(tx, "PAYMENT_UPDATED", status="PENDING", deleted=True)
        self.assertEqual(tx.state, "cancel")

    def test_risk_analysis_is_pending(self):
        tx = self._tx()
        self._notify(
            tx, "PAYMENT_AWAITING_RISK_ANALYSIS", status="AWAITING_RISK_ANALYSIS"
        )
        self.assertEqual(tx.state, "pending")

    def test_unknown_status_is_ignored(self):
        tx = self._tx()
        self._notify(tx, "PAYMENT_OVERDUE", status="OVERDUE")
        self.assertEqual(tx.state, "draft")

    def test_notification_is_idempotent(self):
        tx = self._tx()
        self._notify(tx, "PAYMENT_CONFIRMED")
        self._notify(tx, "PAYMENT_CONFIRMED")
        self._notify(tx, "PAYMENT_RECEIVED", status="RECEIVED")
        self.assertEqual(tx.state, "done")

    def test_installment_webhooks_land_on_the_same_transaction(self):
        tx = self._installments()
        self._notify(tx, "PAYMENT_CONFIRMED", installment="inst-1")
        self.assertEqual(tx.asaas_installment_id, "inst-1")
        found = self.env["payment.transaction"]._get_tx_from_notification_data(
            "asaas",
            {
                "event": "PAYMENT_CONFIRMED",
                "payment": payment_data(id="pay_2", installment="inst-1"),
            },
        )
        self.assertEqual(found, tx)
        # Only the first charge sets the settlement values.
        tx.asaas_net_value = 10.0
        self._notify(
            tx, "PAYMENT_RECEIVED", id="pay_2", installment="inst-1", netValue=99
        )
        self.assertEqual(tx.asaas_net_value, 10.0)

    # === matching the transaction === #

    def test_transaction_found_by_reference(self):
        tx = self._tx()
        found = self.env["payment.transaction"]._get_tx_from_notification_data(
            "asaas", {"payment": {"id": "pay_9", "externalReference": "ASAAS-TEST-1"}}
        )
        self.assertEqual(found, tx)

    def test_transaction_not_found(self):
        with self.assertRaisesRegex(ValidationError, "No transaction"):
            self.env["payment.transaction"]._get_tx_from_notification_data(
                "asaas", {"payment": {"id": "pay_404"}}
            )

    def test_refund_transaction_is_not_a_match(self):
        tx = self._tx()
        tx.provider_reference = "pay_1"
        tx.write({"state": "done"})
        refund = tx._create_child_transaction(100.0, is_refund=True)
        refund.provider_reference = "pay_1"
        found = self.env["payment.transaction"]._get_tx_from_notification_data(
            "asaas", {"payment": {"id": "pay_1"}}
        )
        self.assertEqual(found, tx)

    def test_provider_of_the_token_limits_the_match(self):
        self._tx()
        other = self.provider.copy({"company_id": self.company_id})
        with self.assertRaises(ValidationError):
            self.env["payment.transaction"]._get_tx_from_notification_data(
                "asaas",
                {
                    "provider_id": other.id,
                    "payment": {"externalReference": "ASAAS-TEST-1"},
                },
            )

    # === saved card === #

    def test_card_is_saved_when_asked(self):
        tx = self._tx(tokenize=True)
        self._api_for_payment()
        self._pay(tx)
        token = tx.token_id
        self.assertEqual(token.provider_ref, "tok-1")
        self.assertEqual(token.asaas_customer_id, "cus_1")
        self.assertEqual(token.payment_details, "1111")
        self.assertEqual(token.payment_method_id.code, "visa")
        self._notify(tx, "PAYMENT_RECEIVED", status="RECEIVED")
        self.assertEqual(tx.token_id, token)

    def test_card_is_not_saved_unless_asked(self):
        tx = self._tx()
        self._api_for_payment()
        self._pay(tx)
        self.assertFalse(tx.token_id)

    def test_payment_with_the_saved_card(self):
        token = self._create_token(provider_ref="tok-1", asaas_customer_id="cus_1")
        tx = self._create_transaction(
            "token", token_id=token.id, operation="online_token"
        )
        calls = self._mock_api({("POST", "/payments"): payment_data()})
        tx._send_payment_request()
        payload = calls[0][2]
        self.assertEqual(payload["creditCardToken"], "tok-1")
        self.assertEqual(payload["customer"], "cus_1")
        self.assertNotIn("creditCard", payload)
        self.assertNotIn("creditCardHolderInfo", payload)
        self.assertEqual(tx.state, "done")

    def test_saved_card_is_charged_in_one_installment(self):
        token = self._create_token(provider_ref="tok-1", asaas_customer_id="cus_1")
        tx = self._create_transaction(
            "token", token_id=token.id, operation="online_token", installments=3
        )
        self._mock_api({})
        with self.assertRaisesRegex(ValidationError, "single installment"):
            tx._send_payment_request()

    def test_payment_request_without_token(self):
        tx = self._create_transaction("token", operation="online_token")
        with self.assertRaises(UserError):
            tx._send_payment_request()

    def test_offline_payment_error_is_recorded(self):
        token = self._create_token(provider_ref="tok-1", asaas_customer_id="cus_1")
        tx = self._create_transaction("token", token_id=token.id, operation="offline")
        self._mock_api({("POST", "/payments"): ValidationError("Asaas: Declined")})
        tx._send_payment_request()
        self.assertEqual(tx.state, "error")

    def test_online_payment_error_is_raised(self):
        token = self._create_token(provider_ref="tok-1", asaas_customer_id="cus_1")
        tx = self._create_transaction(
            "token", token_id=token.id, operation="online_token"
        )
        self._mock_api({("POST", "/payments"): ValidationError("Asaas: Declined")})
        with self.assertRaisesRegex(ValidationError, "Declined"):
            tx._send_payment_request()

    # === refund === #

    def _done_tx(self, **values):
        tx = self._tx(**values)
        self._notify(
            tx, "PAYMENT_CONFIRMED", installment=values.get("asaas_installment_id")
        )
        return tx

    def test_full_refund(self):
        tx = self._done_tx()
        calls = self._mock_api(
            {("POST", "/payments/pay_1/refund"): payment_data(status="REFUNDED")}
        )
        refund = tx._send_refund_request()
        self.assertEqual(calls[0][2], {})
        self.assertEqual(refund.amount, -1200.0)
        self.assertEqual(refund.state, "done")

    def test_partial_refund_waits_for_the_webhook(self):
        tx = self._done_tx()
        calls = self._mock_api({("POST", "/payments/pay_1/refund"): payment_data()})
        refund = tx._send_refund_request(amount_to_refund=300.0)
        self.assertEqual(calls[0][2], {"value": 300.0})
        self.assertEqual(refund.state, "pending")
        self._notify(tx, "PAYMENT_REFUND_IN_PROGRESS")
        self.assertEqual(refund.state, "pending")
        self._notify(tx, "PAYMENT_PARTIALLY_REFUNDED")
        self.assertEqual(refund.state, "done")

    def test_refund_of_an_installment_plan(self):
        tx = self._done_tx(installments=12, asaas_installment_id="inst-1")
        calls = self._mock_api(
            {("POST", "/installments/inst-1/refund"): {"id": "inst-1"}}
        )
        refund = tx._send_refund_request()
        self.assertEqual(calls[0][:2], ("POST", "/installments/inst-1/refund"))
        self.assertEqual(refund.state, "pending")
        self._notify(tx, "PAYMENT_REFUNDED", status="REFUNDED", installment="inst-1")
        self.assertEqual(refund.state, "done")
        self._notify(
            tx, "PAYMENT_REFUNDED", id="pay_2", status="REFUNDED", installment="inst-1"
        )
        self.assertEqual(len(tx.child_transaction_ids), 1)

    def test_refund_error_is_raised(self):
        tx = self._done_tx()
        self._mock_api(
            {("POST", "/payments/pay_1/refund"): ValidationError("Asaas: No balance")}
        )
        with self.assertRaisesRegex(ValidationError, "No balance"):
            tx._send_refund_request()

    def test_refund_done_in_the_asaas_panel(self):
        tx = self._done_tx()
        self._notify(tx, "PAYMENT_REFUNDED", status="REFUNDED")
        refund = tx.child_transaction_ids
        self.assertEqual(refund.amount, -1200.0)
        self.assertEqual(refund.state, "done")
        self._notify(tx, "PAYMENT_REFUNDED", status="REFUNDED")
        self.assertEqual(len(tx.child_transaction_ids), 1)

    def test_partial_refund_done_in_the_asaas_panel(self):
        tx = self._done_tx()
        self._notify(
            tx,
            "PAYMENT_PARTIALLY_REFUNDED",
            refunds=[
                {"status": "DONE", "value": 200.0},
                {"status": "CANCELLED", "value": 50.0},
            ],
        )
        self.assertEqual(tx.child_transaction_ids.amount, -200.0)

    def test_installment_refund_done_in_the_panel_is_only_logged(self):
        tx = self._done_tx(installments=3, asaas_installment_id="inst-1")
        self._notify(
            tx,
            "PAYMENT_REFUNDED",
            status="REFUNDED",
            installment="inst-1",
            installmentNumber=1,
        )
        self.assertFalse(tx.child_transaction_ids)

    def test_chargeback_is_logged(self):
        tx = self._done_tx()
        self._notify(tx, "PAYMENT_CHARGEBACK_REQUESTED", status="CHARGEBACK_REQUESTED")
        self.assertEqual(tx.state, "done")

    # === manual capture === #

    def test_manual_capture(self):
        self.provider.capture_manually = True
        tx = self._tx()
        calls = self._api_for_payment(payment_data(status="AUTHORIZED"))
        self._pay(tx)
        self.assertTrue(calls[1][2]["authorizeOnly"])
        self.assertEqual(tx.state, "authorized")
        calls = self._mock_api(
            {("POST", "/payments/pay_1/captureAuthorizedPayment"): payment_data()}
        )
        tx._send_capture_request()
        self.assertEqual(calls[0][2], {})
        self.assertEqual(tx.state, "done")

    def test_void_is_not_available(self):
        self.provider.capture_manually = True
        tx = self._tx()
        self._notify(tx, "PAYMENT_AUTHORIZED", status="AUTHORIZED")
        with self.assertRaisesRegex(UserError, "no request to void"):
            tx._send_void_request()

    # === other providers === #

    def test_other_providers_are_left_alone(self):
        tx = self._create_transaction("redirect", provider_id=self.dummy_provider.id)
        tx.write({"state": "done"})
        self.assertEqual(tx._get_specific_processing_values({"reference": "x"}), {})
        self.assertEqual(
            self.env["payment.transaction"]._get_tx_from_notification_data("none", {}),
            self.env["payment.transaction"],
        )
        tx._process_notification_data({})
        tx._send_refund_request(amount_to_refund=1.0)
        tx._send_capture_request()
        tx._send_void_request()
        tx._send_payment_request()

    def test_processing_values_carry_the_access_token(self):
        tx = self._tx()
        path = (
            "odoo.addons.payment_asaas.models.payment_transaction."
            "payment_utils.generate_access_token"
        )
        with patch(path, return_value="signed") as generate:
            values = tx._get_processing_values()
        self.assertEqual(values["converted_amount"], 120000)
        self.assertEqual(values["access_token"], "signed")
        generate.assert_called_once_with(
            "ASAAS-TEST-1", 120000, self.currency.id, self.partner.id
        )
