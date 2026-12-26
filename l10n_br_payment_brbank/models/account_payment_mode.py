# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .payment_provider import BRBANK


class AccountPaymentMode(models.Model):
    """The payment mode reaches the bank through `payment_provider_id` of
    the base, the single link; this module only shows what the bank does."""

    _inherit = "account.payment.mode"

    payment_provider_code = fields.Selection(related="payment_provider_id.code")
    brbank_capabilities = fields.Char(related="payment_provider_id.brbank_capabilities")
    brbank_sandbox_validated = fields.Boolean(
        related="payment_provider_id.brbank_sandbox_validated"
    )

    @api.constrains("payment_boleto_protest_days", "payment_provider_id")
    def _check_brbank_protest_days(self):
        for mode in self.filtered("payment_boleto_protest_days"):
            provider = mode.payment_provider_id.sudo()
            if provider.code != BRBANK or provider._brbank_protests_on_registration():
                continue
            raise ValidationError(
                _(
                    "The bank of the payment provider %s does not take the protest "
                    "at the registration of the boleto: leave the protest days at 0.",
                    provider.name,
                )
            )

    @api.constrains("payment_boleto_negativation_days", "payment_provider_id")
    def _check_brbank_negativation_days(self):
        for mode in self.filtered("payment_boleto_negativation_days"):
            provider = mode.payment_provider_id.sudo()
            if (
                provider.code != BRBANK
                or provider._brbank_negativates_on_registration()
            ):
                continue
            raise ValidationError(
                _(
                    "The bank of the payment provider %s does not take the "
                    "negativation at the registration of the boleto: leave the "
                    "negativation days at 0.",
                    provider.name,
                )
            )
