# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import MagicMock, patch

from odoo import Command
from odoo.tests import tagged

from odoo.addons.payment_adyen.tests.common import AdyenCommon

REQUEST = "odoo.addons.payment_adyen.models.payment_provider.requests.request"


@tagged("post_install", "-at_install")
class TestAdyenInstallments(AdyenCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.plan = cls.env["payment.installment.plan"].create(
            {
                "name": "Up to 12x",
                "provider_ids": [Command.set(cls.provider.ids)],
                "payment_method_ids": [Command.set(cls.payment_method.ids)],
                "currency_id": cls.currency.id,
                "line_ids": [
                    Command.create({"installments": 3}),
                    Command.create(
                        {
                            "installments": 6,
                            "interest_percent": 5.0,
                            "interest_bearer": "company",
                        }
                    ),
                    Command.create({"installments": 12, "interest_percent": 10.0}),
                ],
            }
        )

    def test_only_options_without_interest_for_the_payer(self):
        self.assertTrue(self.provider.support_installments)
        options = self.provider._get_installment_options(
            self.payment_method, 1200.0, self.currency
        )
        self.assertEqual([o["installments"] for o in options], [1, 3, 6])
        self.plan.line_ids.filtered(lambda line: line.installments < 12).unlink()
        self.assertEqual(
            self.provider._get_installment_options(
                self.payment_method, 1200.0, self.currency
            ),
            [],
        )

    def test_payment_request_carries_the_installments(self):
        tx = self._create_transaction("direct")
        response = MagicMock()
        response.json.return_value = {"resultCode": "Authorised"}
        with patch(REQUEST, return_value=response) as request:
            self.provider._adyen_make_request(
                "/payments", payload={"reference": tx.reference}
            )
            self.assertNotIn("installments", request.call_args.kwargs["json"])
            tx.installments = 6
            self.provider._adyen_make_request(
                "/payments", payload={"reference": tx.reference}
            )
            self.assertEqual(
                request.call_args.kwargs["json"]["installments"], {"value": 6}
            )

    def test_notification_records_the_card_data(self):
        tx = self._create_transaction("direct")
        mastercard = self.env["payment.method"].search(
            [("code", "=", "mastercard")], limit=1
        )
        mastercard.active = True
        tx._process_notification_data(
            {
                "merchantReference": tx.reference,
                "pspReference": self.psp_reference,
                "resultCode": "Authorised",
                "paymentMethod": {"type": "scheme", "brand": "mc"},
                "additionalData": {"authCode": "123456", "installments.value": "6"},
            }
        )
        self.assertEqual(tx.authorization_code, "123456")
        self.assertEqual(tx.installments, 6)
        self.assertEqual(tx.card_brand_id, mastercard)
