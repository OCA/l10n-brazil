from odoo import _, models
from odoo.exceptions import UserError

# Estados em que o boleto da parcela ainda vale no banco.
BOLETO_ACTIVE_STATES = ("draft", "pending", "authorized", "done")


class AccountMove(models.Model):
    _inherit = "account.move"

    def _post(self, soft=True):
        posted = super()._post(soft=soft)
        for move in posted:
            if (
                move.payment_mode_id.generate_boletos_on_invoice
                and move._boleto_is_chargeable()
            ):
                move.generate_boletos()
        return posted

    def _boleto_is_chargeable(self):
        """Only a customer invoice in an inbound payment mode is charged."""
        self.ensure_one()
        return (
            self.move_type == "out_invoice"
            and self.payment_mode_id.payment_type == "inbound"
        )

    def generate_boletos(self):
        """One charge per open installment without a live one, issued by the
        provider of the payment mode."""
        self.ensure_one()
        transactions = self.env["payment.transaction"].sudo()
        if not self._boleto_is_chargeable():
            return transactions
        provider = self.payment_mode_id.payment_provider_id.sudo()
        if not provider:
            raise UserError(
                _(
                    "Could not generate the boletos. No payment provider is "
                    "configured for the selected payment method"
                )
            )
        if not provider._boleto_issues_charges():
            return transactions
        if provider.state == "disabled":
            raise UserError(
                _(
                    "The payment provider %s of the payment mode is disabled.",
                    provider.name,
                )
            )
        installments = self.due_line_ids.sorted(
            lambda line: (line.date_maturity, line.id)
        )
        for index, installment in enumerate(installments, start=1):
            if installment.reconciled or self._boleto_get_active_transactions(
                installment
            ):
                continue
            transaction = transactions.create(
                self._boleto_prepare_transaction_values(installment, index)
            )
            transaction.generate_boleto()
            transactions |= transaction
        return transactions

    def _boleto_prepare_transaction_values(self, installment, index):
        """Values of the transaction that charges `installment`.

        A boleto is charged in reais: an installment in another currency is
        charged by its open amount in the company currency.
        """
        provider = self.payment_mode_id.payment_provider_id.sudo()
        mode = self.payment_mode_id
        company_currency = self.company_id.currency_id
        if self.currency_id == company_currency:
            amount, currency = installment.amount_residual_currency, self.currency_id
        else:
            amount, currency = installment.amount_residual, company_currency
        return {
            "reference": self.env["payment.transaction"]._compute_reference(
                provider.code, prefix=f"{self.name}-{index}"
            ),
            "provider_id": provider.id,
            "payment_method_id": provider._boleto_payment_method().id,
            "partner_id": self.partner_id.commercial_partner_id.id,
            "operation": "offline",
            "is_boleto_payment": True,
            "amount": abs(amount),
            "currency_id": currency.id,
            "due_date": installment.date_maturity,
            "boleto_penalty": mode.payment_boleto_penalty or 0.0,
            "boleto_interest": mode.payment_boleto_interest or 0.0,
            "boleto_instructions": mode.payment_boleto_instructions or "",
            "invoice_ids": [(6, 0, self.ids)],
            "move_line_id": installment.id,
        }

    def _boleto_get_active_transactions(self, moveline):
        """Live boleto transactions of an installment."""
        self.ensure_one()
        return self.transaction_ids.filtered(
            lambda t: t.move_line_id == moveline and t.state in BOLETO_ACTIVE_STATES
        )

    def _boleto_portal_transactions(self):
        """Boletos and Pix charges of the invoice for the portal, open and paid.

        Each installment shows its position in the whole invoice, so a paid first
        installment does not turn the second into "1 of 2".
        """
        self.ensure_one()
        return (
            self.sudo()
            .transaction_ids.filtered(
                lambda t: t.is_boleto_payment
                and (
                    t.state == "done"
                    or (
                        t.state in ("pending", "authorized")
                        and (t.digitable_line or t.pix_copia_cola)
                    )
                )
            )
            .sorted(lambda t: (t.due_date or t.create_date.date(), t.id))
        )

    def _boleto_report_transactions(self):
        """Open boletos and Pix charges of the invoice, for the printed invoice."""
        self.ensure_one()
        return (
            self.sudo()
            .transaction_ids.filtered(
                lambda t: t.is_boleto_payment
                and t.state in ("pending", "authorized")
                and (t.digitable_line or t.pix_copia_cola)
            )
            .sorted(lambda t: (t.due_date or t.create_date.date(), t.id))
        )
