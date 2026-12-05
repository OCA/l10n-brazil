# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo.addons.payment.tests.common import PaymentCommon

REQUEST_PATH = (
    "odoo.addons.payment_asaas.models.payment_provider.PaymentProvider."
    "_asaas_make_request"
)
CARD = {
    "number": "4111 1111 1111 1111",
    "holder": "Maria Souza",
    "expMonth": "12",
    "expYear": "2030",
    "cvv": "123",
}
DEVICE = {
    "colorDepth": 24,
    "screenHeight": 900,
    "screenWidth": 1440,
    "timeZoneOffset": -3,
    "language": "pt-BR",
    "userAgent": "Mozilla/5.0",
    "ignored": "x",
}
CUSTOMER_FOUND = {"data": [{"id": "cus_1"}]}


def payment_data(**values):
    """A charge as Asaas answers it, from its documentation."""
    return {
        "object": "payment",
        "id": "pay_1",
        "customer": "cus_1",
        "installment": None,
        "value": 1200.0,
        "netValue": 1160.5,
        "billingType": "CREDIT_CARD",
        "status": "CONFIRMED",
        "externalReference": "ASAAS-TEST-1",
        "creditDate": "2026-12-30",
        "estimatedCreditDate": "2026-12-30",
        "creditCard": {
            "creditCardNumber": "1111",
            "creditCardBrand": "VISA",
            "creditCardToken": "tok-1",
        },
        "threeDSecureChallengeUrl": None,
        **values,
    }


class AsaasCommon(PaymentCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.currency = cls.env.ref("base.BRL")
        cls.currency.active = True
        cls.provider = cls._prepare_provider(
            "asaas",
            update_values={
                "asaas_api_key": "$aact_hmlg_key",
                "asaas_webhook_token": "webhook-secret",
                "is_published": True,
            },
        )
        brands = (
            cls.env["payment.method"]
            .with_context(active_test=False)
            .search([("code", "in", ("card", "visa", "mastercard", "amex"))])
        )
        brands.active = True
        cls.payment_method = cls.env.ref("payment.payment_method_card")
        cls.payment_method_id = cls.payment_method.id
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
        cls.amount = 1200.0
        cls.reference = "ASAAS-TEST-1"

    def _mock_api(self, responses):
        """Answer the API calls from `{(method, endpoint): answer}`.

        An answer that is an exception is raised. The calls are returned as a list
        of `(method, endpoint, payload, params)`.
        """
        calls = []

        def fake(provider, endpoint, payload=None, method="POST", params=None):
            calls.append((method, endpoint, payload, params))
            answer = responses[(method, endpoint)]
            if isinstance(answer, Exception):
                raise answer
            return answer

        patcher = patch(REQUEST_PATH, new=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return calls

    def _api_for_payment(self, payment=None, extra=None):
        responses = {
            ("GET", "/customers"): CUSTOMER_FOUND,
            ("POST", "/payments"): payment or payment_data(),
        }
        responses.update(extra or {})
        return self._mock_api(responses)

    def _notify(self, tx, event, **payment):
        return tx._handle_notification_data(
            "asaas", {"event": event, "payment": payment_data(**payment)}
        )
