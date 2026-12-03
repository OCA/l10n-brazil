# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo.tools import mute_logger

from odoo.addons.payment.tests.common import PaymentCommon

PROVIDER = "odoo.addons.payment_pagarme.models.payment_provider.PaymentProvider"
REQUEST = f"{PROVIDER}._pagarme_make_request"
FETCH_PDF = f"{PROVIDER}._pagarme_fetch_pdf"

BOLETO_LINE = "34191.75462 24615.781234 41234.510000 3 83840000003090"


def card_charge(
    cents,
    status="paid",
    last_status="captured",
    installments=1,
    brand="Visa",
    message="Transacao autorizada com sucesso",
    **extra,
):
    """A credit card charge, as the documentation shows it."""
    return {
        "id": "ch_card1",
        "amount": cents,
        "status": status,
        "payment_method": "credit_card",
        "last_transaction": {
            "id": "tran_card1",
            "transaction_type": "credit_card",
            "status": last_status,
            "success": status != "failed",
            "installments": installments,
            "acquirer_nsu": "66184",
            "acquirer_auth_code": "890",
            "acquirer_return_code": "00",
            "acquirer_message": message,
            "card": {"brand": brand, "last_four_digits": "0010"},
        },
        **extra,
    }


def pix_charge(cents, status="pending"):
    return {
        "id": "ch_pix1",
        "amount": cents,
        "status": status,
        "payment_method": "pix",
        "last_transaction": {
            "id": "tran_pix1",
            "transaction_type": "pix",
            "status": "waiting_payment" if status == "pending" else "paid",
            "qr_code": "00020101021226840014br.gov.bcb.pix2562pix-h.stone.com.br",
            "qr_code_url": "https://api.pagar.me/core/v5/transactions/tran_pix1/qrcode",
            "expires_at": "2026-12-20T00:00:00Z",
        },
    }


def boleto_charge(cents, status="pending"):
    return {
        "id": "ch_bol1",
        "amount": cents,
        "status": status,
        "payment_method": "boleto",
        "last_transaction": {
            "id": "tran_bol1",
            "transaction_type": "boleto",
            "status": "generated" if status == "pending" else "paid",
            "url": "https://pagar.me",
            "pdf": "https://api.pagar.me/core/v5/transactions/tran_bol1/pdf",
            "line": BOLETO_LINE,
            "barcode": "https://api.pagar.me/core/v5/transactions/tran_bol1/barcode",
            "nosso_numero": "46246157",
            "due_at": "2026-12-20T00:00:00Z",
        },
    }


def order(charge, order_id="or_1", status=None):
    return {
        "id": order_id,
        "code": "ref",
        "status": status or charge["status"],
        "charges": [charge],
    }


# The tests cause on purpose the warnings these loggers write.
EXPECTED_LOGGERS = (
    "odoo.http",
    "odoo.addons.payment_pagarme.models.payment_provider",
    "odoo.addons.payment_pagarme.models.payment_transaction",
    "odoo.addons.payment_pagarme.controllers.main",
)


class MuteExpectedLogs:
    def setUp(self):
        super().setUp()
        for name in EXPECTED_LOGGERS:
            muted = mute_logger(name)
            muted.__enter__()
            self.addCleanup(muted.__exit__, None, None, None)


class PagarmeCommon(MuteExpectedLogs, PaymentCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.currency = cls._prepare_currency("BRL")
        cls.amount = 1000.0
        cls.provider = cls._prepare_provider(
            "pagarme",
            update_values={
                "pagarme_public_key": "pk_test_123",
                "pagarme_secret_key": "sk_test_123",
            },
        )
        cls.partner = cls.env["res.partner"].create(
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
        cls.methods = {
            code: cls.env.ref(f"payment.payment_method_{code}")
            for code in ("card", "visa", "pix", "boleto")
        }
        for method in cls.methods.values():
            method.active = True

    def _tx(self, kind="card", flow="direct", **values):
        method = self.methods[kind]
        return self._create_transaction(
            flow,
            payment_method_id=method.id,
            reference=values.pop("reference", f"PGM-{kind}-{flow}"),
            **values,
        )

    def _mock(self, *answers):
        """The API answers, in order (one answer repeats)."""
        if len(answers) == 1:
            return patch(REQUEST, return_value=answers[0])
        return patch(REQUEST, side_effect=list(answers))
