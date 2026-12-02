# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    def _boleto_issues_charges(self):
        """Whether the provider issues a boleto or Pix charge per installment."""
        self.ensure_one()
        return False

    def _boleto_payment_method(self):
        """Payment method of the charges the provider issues."""
        self.ensure_one()
        return (
            self.env["payment.method"]
            .with_context(active_test=False)
            ._get_from_code("boleto")
        )
