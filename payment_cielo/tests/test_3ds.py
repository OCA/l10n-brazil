# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from .common import CieloCommon

TOKEN = (
    "odoo.addons.payment_cielo.models.payment_provider.PaymentProvider."
    "_cielo_get_3ds_access_token"
)
AUTHENTICATED = {
    "Cavv": "Y2FyZGluYWxjb21tZXJjZWF1dGg=",
    "Xid": None,
    "Eci": "05",
    "Version": "2.2.0",
    "ReferenceId": "973cf83d-b378-43d5-84b6-ce1531475f2a",
    "event": "onSuccess",
}


@tagged("post_install", "-at_install")
class Test3DS(CieloCommon):
    def _payment(self, external_authentication, **values):
        tx = self._tx(**values)
        request = self._sale(tx, external_authentication=external_authentication)
        return tx, self._sent(request)["Payment"]

    def test_disabled_sends_nothing(self):
        _tx, payment = self._payment(AUTHENTICATED)
        self.assertNotIn("ExternalAuthentication", payment)
        self.assertNotIn("Authenticate", payment)

    def test_authenticated_without_challenge_or_with_it(self):
        # What the script returns is the same, with or without the challenge.
        self.cielo.cielo_3ds_mode = "required"
        tx, payment = self._payment(AUTHENTICATED)
        self.assertTrue(payment["Authenticate"])
        self.assertEqual(
            payment["ExternalAuthentication"],
            {
                "Cavv": "Y2FyZGluYWxjb21tZXJjZWF1dGg=",
                "Eci": 5,
                "Version": "2.2.0",
                "ReferenceId": "973cf83d-b378-43d5-84b6-ce1531475f2a",
            },
        )
        self.assertEqual(tx.state, "done")

    def test_required_refuses_a_card_not_authenticated(self):
        self.cielo.cielo_3ds_mode = "required"
        tx = self._tx()
        for outcome in (None, {}, {"Eci": "07", "event": "onUnenrolled"}):
            with self.assertRaises(ValidationError):
                tx._cielo_create_sale(
                    card_data=self.card_data, external_authentication=outcome
                )

    def test_optional_goes_on_without_authentication(self):
        self.cielo.cielo_3ds_mode = "optional"
        _tx, payment = self._payment({"Eci": "07", "ReferenceId": "x", "Version": ""})
        self.assertFalse(payment["Authenticate"])
        self.assertEqual(
            payment["ExternalAuthentication"], {"Eci": 7, "ReferenceId": "x"}
        )
        _tx, payment = self._payment(None)
        self.assertFalse(payment["Authenticate"])
        self.assertNotIn("ExternalAuthentication", payment)

    def test_a_bad_eci_is_dropped_and_unknown_keys_ignored(self):
        self.cielo.cielo_3ds_mode = "optional"
        _tx, payment = self._payment({"Eci": "x", "Forged": "1", "Cavv": "abc"})
        self.assertEqual(payment["ExternalAuthentication"], {"Cavv": "abc"})

    def test_token_payment_is_not_authenticated(self):
        self.cielo.cielo_3ds_mode = "required"
        token = self._create_token(provider_ref="db62dc71", cielo_card_brand="Visa")
        tx = self._tx("token", token_id=token.id, operation="online_token")
        self.assertEqual(tx._cielo_prepare_authentication(None), {})

    def test_params_of_the_script(self):
        self.cielo.cielo_3ds_mode = "optional"
        tx = self._tx(
            installments=3,
            installment_interest_amount=50.0,
            installment_interest_bearer="customer",
        )
        with patch(TOKEN, return_value="jwt"):
            params = tx._cielo_get_3ds_params("200.1.2.3")
        self.assertEqual(params["access_token"], "jwt")
        self.assertEqual(params["environment"], "SDB")
        self.assertTrue(params["script_url"].endswith("BP.Mpi.3ds21.min.js"))
        fields_ = params["fields"]
        self.assertEqual(fields_["bpmpi_totalamount"], "100000")
        self.assertEqual(fields_["bpmpi_installments"], "3")
        self.assertEqual(fields_["bpmpi_currency"], "BRL")
        self.assertEqual(fields_["bpmpi_paymentmethod"], "Credit")
        self.assertEqual(fields_["bpmpi_device_ipaddress"], "200.1.2.3")
        self.assertEqual(fields_["bpmpi_billto_email"], "maria@example.com")
        self.assertEqual(fields_["bpmpi_billto_phonenumber"], "5511987654321")
        self.assertEqual(fields_["bpmpi_billto_state"], "SP")
        self.assertEqual(fields_["bpmpi_billto_street1"], "Rua das Flores 100")
        self.assertEqual(fields_["bpmpi_ordernumber"], tx._cielo_merchant_order_id())
        self.cielo.state = "enabled"
        with patch(TOKEN, return_value="jwt"):
            params = tx._cielo_get_3ds_params("")
        self.assertEqual(params["environment"], "PRD")

    def test_params_need_3ds_enabled(self):
        with self.assertRaises(ValidationError):
            self._tx()._cielo_get_3ds_params("200.1.2.3")
