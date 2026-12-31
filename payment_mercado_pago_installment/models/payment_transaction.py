# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging

from odoo import models

from odoo.addons.payment_mercado_pago import const

_logger = logging.getLogger(__name__)

# The core maps `card` and `paypal`; the card brands of Mercado Pago that do not
# have the code of the payment method are added here. The debit brands
# (`debvisa`, `debmaster`, `debelo`) are the credit ones with a prefix.
BRAND_MAPPING = {**const.PAYMENT_METHODS_MAPPING, "mastercard": "master"}


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    def _mercado_pago_prepare_preference_request_payload(self):
        """The checkout offers up to the installments chosen on the payment form
        (Mercado Pago takes the number as a ceiling and calculates the interest)."""
        payload = super()._mercado_pago_prepare_preference_request_payload()
        if self.installments > 1:
            payload["payment_methods"] = {
                **payload.get("payment_methods", {}),
                "installments": self.installments,
                "default_installments": self.installments,
            }
        return payload

    def _process_notification_data(self, notification_data):
        super()._process_notification_data(notification_data)
        if self.provider_code != "mercado_pago" or not self.provider_reference:
            return
        try:
            payment = self.provider_id._mercado_pago_make_request(
                f"/v1/payments/{self.provider_reference}", method="GET"
            )
            values = self._mercado_pago_get_installment_values(payment)
        except Exception:
            # The notification is already processed: what Mercado Pago charged
            # is extra information and must not undo it.
            _logger.warning(
                "Mercado Pago: could not read the installment data of the payment "
                "of transaction %s",
                self.reference,
                exc_info=True,
            )
            return
        self.write(values)

    def _mercado_pago_get_installment_values(self, payment):
        """What Mercado Pago actually charged: installments, total paid, interest
        and the card data.

        When the company charges the interest, the amount of the transaction
        already has it: what Mercado Pago adds is only recorded in
        `amount_charged`, the interest of the company is kept as it is.
        """
        self.ensure_one()
        values = {}
        installments = payment.get("installments")
        if installments:
            values["installments"] = installments
        details = payment.get("transaction_details") or {}
        total_paid = details.get("total_paid_amount")
        if total_paid:
            values["amount_charged"] = total_paid
            interest = self.currency_id.round(total_paid - self.amount)
            if (
                self.installment_interest_charged_by != "merchant"
                and self.currency_id.compare_amounts(interest, 0.0) > 0
            ):
                values.update(
                    {
                        "installment_interest_amount": interest,
                        "installment_interest_bearer": "customer",
                        "installment_interest_charged_by": "provider",
                    }
                )
        if payment.get("authorization_code"):
            values["authorization_code"] = payment["authorization_code"]
        brand_code = payment.get("payment_method_id")
        if brand_code:
            brand = self.env["payment.method"]._get_from_code(
                brand_code.removeprefix("deb"), mapping=BRAND_MAPPING
            )
            if brand and not brand.is_primary:
                values["card_brand_id"] = brand.id
        return values
