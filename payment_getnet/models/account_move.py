# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import _, models
from odoo.exceptions import UserError


class AccountMove(models.Model):
    _inherit = "account.move"

    def generate_boletos(self):
        provider = self.payment_mode_id.payment_provider_id.sudo()
        if provider.code == "getnet":
            self._getnet_create_charges()
        return super().generate_boletos()

    def _getnet_create_charges(self):
        """Issue one Getnet charge (boleto or Pix, as the provider says) for each
        open installment that has no live one."""
        self.ensure_one()
        provider = self.payment_mode_id.payment_provider_id.sudo()
        if provider.state == "disabled":
            raise UserError(
                _(
                    "The payment provider %s of the payment mode is disabled.",
                    provider.name,
                )
            )
        transactions = self.env["payment.transaction"].sudo()
        installments = self.due_line_ids.sorted(
            lambda line: (line.date_maturity, line.id)
        )
        for index, installment in enumerate(installments, start=1):
            if installment.reconciled or self._boleto_get_active_transactions(
                installment
            ):
                continue
            transaction = transactions.create(
                self._getnet_prepare_transaction_values(installment, index)
            )
            transaction._getnet_register()
            transactions |= transaction
        return transactions

    def _getnet_prepare_transaction_values(self, installment, index):
        """Values of the transaction that charges `installment`."""
        provider = self.payment_mode_id.payment_provider_id.sudo()
        mode = self.payment_mode_id
        method = provider.payment_method_ids.filtered(
            lambda m: m.code == provider.getnet_invoice_charge
        )[:1]
        if not method:
            raise UserError(
                _(
                    "The payment provider %(provider)s has no %(method)s payment "
                    "method.",
                    provider=provider.name,
                    method=provider.getnet_invoice_charge,
                )
            )
        attempt = len(
            self.transaction_ids.filtered(
                lambda t: t.move_line_id == installment and t.provider_code == "getnet"
            )
        )
        return {
            "reference": self.env["payment.transaction"]._compute_reference(
                provider.code, prefix=f"{self.name}-{index}-{attempt}"
            ),
            "provider_id": provider.id,
            "payment_method_id": method.id,
            "partner_id": self.partner_id.commercial_partner_id.id,
            "operation": "offline",
            "is_boleto_payment": True,
            "amount": abs(installment.amount_residual_currency),
            "currency_id": self.currency_id.id,
            "due_date": installment.date_maturity,
            "boleto_penalty": mode.payment_boleto_penalty or 0.0,
            "boleto_interest": mode.payment_boleto_interest or 0.0,
            "boleto_instructions": mode.payment_boleto_instructions or "",
            "invoice_ids": [(6, 0, self.ids)],
            "move_line_id": installment.id,
        }
