# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    def _compute_feature_support_fields(self):
        res = super()._compute_feature_support_fields()
        self.filtered(lambda p: p.code == "mercado_pago").update(
            {"support_installments": True}
        )
        return res

    def _get_installment_options(self, payment_method, amount, currency, **kwargs):
        """Mercado Pago calculates the interest and the number of installments
        sent is a ceiling: the selector does not show a total of its own."""
        options = super()._get_installment_options(
            payment_method, amount, currency, **kwargs
        )
        if self.code != "mercado_pago":
            return options
        for option in options:
            if option["installments"] > 1:
                option["label"] = self.env._(
                    "Up to %(count)sx, interest calculated by Mercado Pago",
                    count=option["installments"],
                )
        return options
