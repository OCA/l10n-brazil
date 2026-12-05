# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    def _process_notification_data(self, notification_data):
        super()._process_notification_data(notification_data)
        if self.provider_code != "adyen":
            return
        additional_data = notification_data.get("additionalData") or {}
        values = {}
        if additional_data.get("authCode"):
            values["authorization_code"] = additional_data["authCode"]
        installments = additional_data.get("installments.value")
        if installments:
            values["installments"] = int(installments)
        # The core already stored the brand of the card as the payment method.
        brand = self.payment_method_id
        if brand and not brand.is_primary:
            values["card_brand_id"] = brand.id
        if values:
            self.write(values)
