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
        self.ensure_one()
        if not self._boleto_is_chargeable():
            return
        if not self.payment_mode_id.payment_provider_id:
            raise UserError(
                _(
                    "Could not generate the boletos. No payment provider is "
                    "configured for the selected payment method"
                )
            )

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
