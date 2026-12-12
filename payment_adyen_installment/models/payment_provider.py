# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    def _compute_feature_support_fields(self):
        res = super()._compute_feature_support_fields()
        self.filtered(lambda p: p.code == "adyen").update(
            {"support_installments": True}
        )
        return res

    def _get_installment_options(self, payment_method, amount, currency, **kwargs):
        """Adyen charges the amount of the transaction: an option whose interest
        the customer pays to the issuer would be charged without it. Only the
        options without interest for the payer are offered."""
        options = super()._get_installment_options(
            payment_method, amount, currency, **kwargs
        )
        if self.code != "adyen":
            return options
        options = [
            option
            for option in options
            if option["interest_bearer"] != "customer"
            or option.get("interest_charged_by") == "merchant"
        ]
        return options if len(options) > 1 else []

    def _adyen_make_request(self, endpoint, *args, **kwargs):
        """Add the installments to the payment request (the core passes the
        payload by keyword)."""
        payload = kwargs.get("payload")
        if endpoint == "/payments" and payload and payload.get("reference"):
            tx = self.env["payment.transaction"].search(
                [("reference", "=", payload["reference"])], limit=1
            )
            if tx.installments > 1:
                kwargs["payload"] = {
                    **payload,
                    "installments": {"value": tx.installments},
                }
        return super()._adyen_make_request(endpoint, *args, **kwargs)
