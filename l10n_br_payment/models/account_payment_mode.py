# Copyright 2025 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

# Inbound CNAB payment methods (l10n_br_account_payment_order): the payment order
# of such a mode already registers a boleto for each installment.
CNAB_PAYMENT_METHOD_CODES = ("240", "400", "500")


class AccountPaymentMode(models.Model):
    _inherit = "account.payment.mode"

    generate_boletos_on_invoice = fields.Boolean(
        string="Generate boletos on invoice?",
        help=(
            "If true, when confirming the invoice with this payment method, "
            "the boletos will be automatically generated using the associated "
            "payment provider"
        ),
    )

    payment_boleto_penalty = fields.Float(
        string="Penalty",
        help=(
            "Penalty fee for overdue payments. "
            "This value will be added to the total amount of the invoice."
        ),
    )

    payment_boleto_interest = fields.Float(
        string="Interest",
        help=(
            "Interest fee for overdue payments. "
            "This value will be added to the total amount of the invoice."
        ),
    )
    payment_boleto_protest_days = fields.Integer(
        string="Protest After (Days)",
        help="Days after the due date for the bank to protest an unpaid boleto, "
        "when the bank takes the protest at the registration. 0: no protest.",
    )
    payment_boleto_negativation_days = fields.Integer(
        string="Negativation After (Days)",
        help="Days after the due date for the bank to report the payer of an unpaid "
        "boleto to a credit bureau, when the bank takes the negativation at the "
        "registration. 0: no negativation.",
    )
    boleto_interest_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Interest Received Account",
        check_company=True,
        domain="[('account_type', 'in', ('income', 'income_other'))]",
        help=(
            "Account that receives the interest and penalty the bank charged on top "
            "of the boleto. Without it, the excess of a boleto paid with a larger "
            "amount stays open on the invoice."
        ),
    )
    boleto_discount_account_id = fields.Many2one(
        comodel_name="account.account",
        string="Discount Granted Account",
        check_company=True,
        domain=(
            "[('account_type', 'not in', ('asset_receivable', 'liability_payable'))]"
        ),
        help=(
            "Account that receives the discount granted when the boleto is paid "
            "with a smaller amount within the early payment discount of the "
            "payment term. Empty uses the cash discount account of the company."
        ),
    )
    payment_boleto_instructions = fields.Text(
        string="Instructions",
        help=(
            "Instructions to be printed on the boleto. "
            "This field is used to provide additional information to the payer."
        ),
    )

    payment_provider_id = fields.Many2one(
        comodel_name="payment.provider", string="Payment provider"
    )

    @api.constrains(
        lambda self: [
            name
            for name in (
                "generate_boletos_on_invoice",
                "payment_method_id",
                "payment_order_ok",
            )
            if name in self._fields
        ]
    )
    def _check_generate_boletos_without_payment_order(self):
        if "payment_order_ok" not in self._fields:
            return
        for mode in self:
            if (
                mode.generate_boletos_on_invoice
                and mode.payment_order_ok
                and mode.payment_method_id.payment_type == "inbound"
                and mode.payment_method_id.code in CNAB_PAYMENT_METHOD_CODES
            ):
                raise ValidationError(
                    _(
                        "The payment mode %s registers the boletos through its "
                        "payment orders (CNAB). Disable Generate boletos on invoice, "
                        "or use another payment mode for the boletos of the payment "
                        "provider, so an installment is not charged twice.",
                        mode.name,
                    )
                )

    @api.constrains("payment_boleto_protest_days", "payment_boleto_negativation_days")
    def _check_payment_boleto_protest_negativation(self):
        for mode in self:
            if (
                mode.payment_boleto_protest_days < 0
                or mode.payment_boleto_negativation_days < 0
            ):
                raise ValidationError(
                    _("The protest and negativation days cannot be negative.")
                )
            if (
                mode.payment_boleto_protest_days
                and mode.payment_boleto_negativation_days
            ):
                raise ValidationError(
                    _(
                        "A boleto is either protested or negativated: leave one of "
                        "the two days at 0."
                    )
                )
