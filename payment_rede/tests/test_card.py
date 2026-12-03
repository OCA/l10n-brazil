# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from ..models.payment_transaction import _ascii_name
from .common import BROWSER, MAKE_REQUEST, RedeCommon, authorization, query

THREE_D_SECURE_URL = "https://scommerce.userede.com.br/adquirencia/mpi/auth?token=abc"


@tagged("post_install", "-at_install")
class TestRedeCard(RedeCommon):
    def test_paid_in_full(self):
        tx = self._create_rede_tx()
        url, request = self._send(tx, authorization())
        self.assertFalse(url)
        endpoint, payload = request.call_args.args
        self.assertEqual(endpoint, "transactions")
        self.assertEqual(
            payload,
            {
                "capture": True,
                "kind": "credit",
                "reference": tx.rede_reference,
                "amount": 100000,
                "cardholderName": "Joao da Silva",
                "cardNumber": "5448280000000007",
                "expirationMonth": 12,
                "expirationYear": 2030,
                "securityCode": "235",
                "subscription": False,
                "origin": 1,
            },
        )
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.provider_reference, "8345000363484052380")
        self.assertEqual(tx.acquirer_reference, "663206341")
        self.assertEqual(tx.authorization_code, "186376")
        self.assertEqual(
            tx.card_brand_id, self.env.ref("payment.payment_method_mastercard")
        )
        self.assertEqual(tx.installments, 1)

    def test_soft_descriptor_is_sent(self):
        self.rede.rede_soft_descriptor = "LOJA KMEE"
        tx = self._create_rede_tx()
        _url, request = self._send(tx, authorization())
        self.assertEqual(request.call_args.args[1]["softDescriptor"], "LOJA KMEE")

    def test_interest_paid_by_the_customer_is_charged(self):
        tx = self._create_rede_tx(
            installments=3,
            installment_interest_amount=50.0,
            installment_interest_bearer="customer",
            installment_interest_charged_by="provider",
        )
        self.assertEqual(tx.amount_charged, 1050.0)
        _url, request = self._send(tx, authorization(amount=105000, installments=3))
        payload = request.call_args.args[1]
        self.assertEqual(payload["installments"], 3)
        self.assertEqual(payload["amount"], 105000)
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.installments, 3)

    def test_interest_paid_by_the_company_charges_the_amount(self):
        tx = self._create_rede_tx(
            installments=6,
            installment_interest_amount=80.0,
            installment_interest_bearer="company",
        )
        _url, request = self._send(tx, authorization(installments=6))
        self.assertEqual(request.call_args.args[1]["amount"], 100000)
        self.assertEqual(request.call_args.args[1]["installments"], 6)

    def test_interest_charged_by_the_merchant_charges_the_amount(self):
        tx = self._create_rede_tx(
            installments=4,
            installment_interest_amount=80.0,
            installment_interest_bearer="customer",
            installment_interest_charged_by="merchant",
        )
        _url, request = self._send(tx, authorization(installments=4))
        self.assertEqual(request.call_args.args[1]["amount"], 100000)

    def test_installments_returned_by_rede_prevail(self):
        tx = self._create_rede_tx(installments=3)
        self._send(tx, authorization(installments=2))
        self.assertEqual(tx.installments, 2)

    def test_installments_out_of_range(self):
        tx = self._create_rede_tx(installments=13)
        with self.assertRaises(ValidationError):
            tx._rede_send_card_payment({})

    def test_transaction_sent_twice(self):
        tx = self._create_rede_tx()
        self._send(tx, authorization())
        with self.assertRaises(ValidationError):
            self._send(tx, authorization())

    def test_declined(self):
        tx = self._create_rede_tx()
        self._send(tx, {"returnCode": "51", "returnMessage": "Not authorized"})
        self.assertEqual(tx.state, "error")
        self.assertIn("51", tx.state_message)

    def test_amount_that_does_not_match(self):
        tx = self._create_rede_tx()
        self._send(tx, authorization(amount=1))
        self.assertEqual(tx.state, "error")

    def test_manual_capture_and_void(self):
        self.rede.capture_manually = True
        tx = self._create_rede_tx()
        _url, request = self._send(tx, authorization())
        self.assertFalse(request.call_args.args[1]["capture"])
        self.assertEqual(tx.state, "authorized")
        with patch(MAKE_REQUEST, return_value={"returnCode": "00"}) as capture:
            tx._send_capture_request()
        self.assertEqual(
            capture.call_args.args,
            (f"transactions/{tx.provider_reference}", {"amount": 100000}),
        )
        self.assertEqual(capture.call_args.kwargs, {"method": "PUT"})
        self.assertEqual(tx.state, "done")

        voided = self._create_rede_tx(reference="Test void")
        self._send(voided, authorization())
        with patch(MAKE_REQUEST, return_value={"returnCode": "360"}) as void:
            voided._send_void_request()
        self.assertEqual(
            void.call_args.args[0], f"transactions/{voided.provider_reference}/refunds"
        )
        self.assertEqual(voided.state, "cancel")

    def test_capture_and_void_refused(self):
        self.rede.capture_manually = True
        tx = self._create_rede_tx()
        self._send(tx, authorization())
        with patch(
            MAKE_REQUEST, return_value={"returnCode": "99", "returnMessage": "no"}
        ):
            with self.assertRaises(ValidationError):
                tx._send_capture_request()
            with self.assertRaises(ValidationError):
                tx._send_void_request()
        self.assertEqual(tx.state, "authorized")

    def test_other_providers_are_left_alone(self):
        tx = self._create_transaction(
            "direct", provider_id=self.dummy_provider.id, payment_method_id=self.card.id
        )
        self.assertEqual(tx._get_specific_processing_values({"reference": "x"}), {})
        tx._process_notification_data({})
        self.assertEqual(
            self.env["payment.transaction"]._get_tx_from_notification_data("none", {}),
            self.env["payment.transaction"],
        )

    def test_processing_values_carry_the_access_token(self):
        tx = self._create_rede_tx()
        with patch(
            "odoo.addons.payment.utils.generate_access_token",
            new=self._generate_test_access_token,
        ):
            values = tx._get_specific_processing_values(
                {"reference": tx.reference, "partner_id": self.partner.id}
            )
        self.assertEqual(
            values["access_token"],
            self._generate_test_access_token(tx.reference, self.partner.id),
        )

    def test_reference_is_prefix_and_id(self):
        tx = self._create_transaction("direct", payment_method_id=self.card.id)
        self.assertEqual(tx._rede_get_reference(), f"ODOO{tx.id}")
        self.assertEqual(tx._rede_get_reference(), f"ODOO{tx.id}")

    def test_holder_name_is_plain(self):
        self.assertEqual(_ascii_name("Joao Antonio"), "Joao Antonio")
        self.assertEqual(_ascii_name("Jose Conceicao 3rd."), "Jose Conceicao rd")
        self.assertEqual(_ascii_name("J" * 40), "J" * 30)
        self.assertEqual(_ascii_name(None), "")
        self.assertEqual(_ascii_name("Ángela"), "Angela")


@tagged("post_install", "-at_install")
class TestRedeThreeDSecure(RedeCommon):
    def _challenge_response(self):
        return {
            "dateTime": "2026-11-28T10:01:03.000-03:00",
            "threeDSecure": {"embedded": True, "url": THREE_D_SECURE_URL},
            "returnCode": "220",
            "returnMessage": "Transaction request with authentication received.",
        }

    def test_challenge_is_required(self):
        self.rede.rede_three_d_secure = "optional"
        tx = self._create_rede_tx()
        url, request = self._send(
            tx,
            self._challenge_response(),
            browser=BROWSER,
            ip_address="187.1.2.3",
            user_agent="Mozilla/5.0",
        )
        self.assertEqual(url, THREE_D_SECURE_URL)
        self.assertEqual(tx.state, "pending")
        self.assertFalse(tx.provider_reference)
        payload = request.call_args.args[1]
        three_d_secure = payload["threeDSecure"]
        self.assertEqual(three_d_secure["onFailure"], "continue")
        self.assertTrue(three_d_secure["embedded"])
        self.assertEqual(three_d_secure["ipAddress"], "187.1.2.3")
        self.assertEqual(three_d_secure["userAgent"], "Mozilla/5.0")
        self.assertEqual(three_d_secure["device"]["screenWidth"], 1280)
        self.assertEqual(three_d_secure["device"]["deviceType3ds"], "BROWSER")
        self.assertEqual(three_d_secure["device"]["timeZoneOffset"], 3)
        billing = three_d_secure["billing"]
        self.assertEqual(billing["postalCode"], "01001-000")
        self.assertEqual(billing["state"], "SP")
        self.assertEqual(billing["phoneNumber"], "11987654321")
        urls = {item["kind"]: item["url"] for item in payload["urls"]}
        self.assertEqual(
            set(urls),
            {"threeDSecureSuccess", "threeDSecureFailure", "threeDSecureCallback"},
        )
        self.assertTrue(
            urls["threeDSecureSuccess"].endswith(f"/ok/{tx.rede_reference}")
        )
        for url_value in urls.values():
            self.assertLessEqual(len(url_value), 87)

    def test_challenge_then_approved(self):
        self.rede.rede_three_d_secure = "required"
        tx = self._create_rede_tx()
        _url, request = self._send(tx, self._challenge_response())
        self.assertEqual(
            request.call_args.args[1]["threeDSecure"]["onFailure"], "decline"
        )
        with patch(MAKE_REQUEST, return_value=query()) as consult:
            tx._rede_sync()
        self.assertEqual(
            consult.call_args.kwargs["params"], {"reference": tx.rede_reference}
        )
        self.assertEqual(tx.state, "done")
        self.assertEqual(tx.provider_reference, "8345000363484052380")
        with patch(MAKE_REQUEST, return_value=query()) as consult:
            tx._rede_sync()
        self.assertEqual(consult.call_args.args[0], "transactions/8345000363484052380")

    def test_challenge_not_answered_yet(self):
        self.rede.rede_three_d_secure = "optional"
        tx = self._create_rede_tx()
        self._send(tx, self._challenge_response())
        with patch(
            MAKE_REQUEST,
            return_value={
                "returnCode": "78",
                "returnMessage": "Transaction does not exist",
            },
        ):
            tx._rede_sync()
        self.assertEqual(tx.state, "pending")

    def test_no_challenge_needed(self):
        self.rede.rede_three_d_secure = "optional"
        tx = self._create_rede_tx()
        url, _request = self._send(
            tx,
            authorization(threeDSecure={"embedded": True, "returnCode": "201"}),
            ip_address="2001:db8::1",
        )
        self.assertFalse(url)
        self.assertEqual(tx.state, "done")

    def test_ipv6_is_not_sent(self):
        self.rede.rede_three_d_secure = "optional"
        tx = self._create_rede_tx()
        _url, request = self._send(
            tx, authorization(), ip_address="2001:db8::1", browser=None
        )
        self.assertNotIn("ipAddress", request.call_args.args[1]["threeDSecure"])
        self.assertEqual(
            request.call_args.args[1]["threeDSecure"]["device"]["timeZoneOffset"], 3
        )


@tagged("post_install", "-at_install")
class TestRedeCardNotifications(RedeCommon):
    def _notify(self, tx, response):
        return self.env["payment.transaction"]._handle_notification_data(
            "rede", {"response": response}
        )

    def test_status_of_the_query(self):
        for status, manual, expected in (
            ("Approved", False, "done"),
            ("Pending", True, "authorized"),
            ("Pending", False, "pending"),
            ("Denied", False, "error"),
            ("Canceled", False, "cancel"),
        ):
            self.rede.capture_manually = manual
            tx = self._create_rede_tx(reference=f"T-{status}-{manual}")
            found = self._notify(tx, query(status, reference=tx.rede_reference))
            self.assertEqual(found, tx)
            self.assertEqual(tx.state, expected, (status, manual))

    def test_found_by_the_id_of_rede(self):
        tx = self._create_rede_tx()
        tx.provider_reference = "8345000363484052380"
        response = query()
        response["authorization"].pop("reference")
        self.assertEqual(self._notify(tx, response), tx)
        self.assertEqual(tx.state, "done")

    def test_unknown_transaction(self):
        with self.assertRaises(ValidationError):
            self._notify(None, query(reference="NOPE1", tid="1"))

    def test_settled_transaction_is_not_moved(self):
        tx = self._create_rede_tx()
        self._notify(tx, query(reference=tx.rede_reference))
        self.assertEqual(tx.state, "done")
        self._notify(tx, query("Canceled", reference=tx.rede_reference))
        self.assertEqual(tx.state, "done")

    def test_unknown_brand(self):
        tx = self._create_rede_tx()
        response = query(reference=tx.rede_reference)
        response["authorization"]["brand"]["name"] = "Banescard"
        response["authorization"]["cardBin"] = "999999"
        self._notify(tx, response)
        self.assertFalse(tx.card_brand_id)
        self.assertEqual(
            tx._rede_find_brand("American Express"),
            self.env.ref("payment.payment_method_amex"),
        )

    def test_brand_from_bin(self):
        """The live API answers without the brand object: the BIN gives the brand."""
        tx = self._create_rede_tx()
        response = query(reference=tx.rede_reference)
        del response["authorization"]["brand"]
        self._notify(tx, response)
        self.assertEqual(
            tx.card_brand_id, self.env.ref("payment.payment_method_mastercard")
        )

    def test_three_d_secure_zip_code_of_another_shape(self):
        """Rede refuses a zip code that is not 00000-000: it is left out."""
        self.rede.rede_three_d_secure = "optional"
        tx = self._create_rede_tx()
        tx.partner_id.zip = "94523"
        values = tx._rede_get_three_d_secure_values({}, "187.1.2.3", "Mozilla/5.0")
        self.assertNotIn("postalCode", values["billing"])
        self.assertEqual(values["billing"]["state"], "SP")
