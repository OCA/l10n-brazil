# Copyright 2025 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from urllib.parse import quote_plus

from odoo import _, fields, models
from odoo.tools import float_round


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    is_boleto_payment = fields.Boolean("Is boleto payment")
    due_date = fields.Date()
    our_number = fields.Char()
    digitable_line = fields.Char()
    barcode = fields.Char()
    boleto_pdf = fields.Binary(string="Boleto PDF")
    pix_copia_cola = fields.Text(string="Pix Copy and Paste", readonly=True, copy=False)
    txid = fields.Char(string="Pix TXID", readonly=True, copy=False, index=True)
    boleto_penalty = fields.Float(
        string="Penalty",
        help=(
            "Penalty fee for overdue payments. "
            "This value will be added to the total amount of the invoice."
        ),
    )
    boleto_interest = fields.Float(
        string="Interest",
        help=(
            "Interest fee for overdue payments. "
            "This value will be added to the total amount of the invoice."
        ),
    )
    boleto_instructions = fields.Text(
        string="Instructions",
        help=(
            "Instructions to be printed on the boleto. "
            "This field is used to provide additional information to the payer."
        ),
    )
    provider_technical_info = fields.Text(
        string="Technical Information",
        help="Technical information about the payment transaction.",
    )
    move_line_id = fields.Many2one(
        comodel_name="account.move.line",
        string="Installment",
        readonly=True,
        index=True,
        ondelete="restrict",
        help="Receivable line (installment) charged by this boleto. When set, "
        "the payment reconciles only this installment.",
    )

    def _create_payment(self, **extra_create_values):
        """Settle only the installment of the boleto, not the oldest open one.

        A paid amount that differs from the installment is settled as interest
        (more) or as granted discount (less) when the charges and discounts of
        the title explain the difference; anything else stays open.
        """
        if self.move_line_id and "write_off_line_vals" not in extra_create_values:
            write_off_line_vals = self._boleto_settlement_write_off_vals()
            if write_off_line_vals:
                extra_create_values["write_off_line_vals"] = write_off_line_vals
        payment = super()._create_payment(**extra_create_values)
        if self.move_line_id:
            self._boleto_reconcile_installment(payment)
        return payment

    def _boleto_reconcile_installment(self, payment):
        """Reconcile the payment with the boleto installment; any excess stays open."""
        self.ensure_one()
        counterpart = payment.move_id.line_ids.filtered(
            lambda line: line.account_id == payment.destination_account_id
        )
        counterpart.remove_move_reconcile()
        installment = self.move_line_id
        if installment.reconciled or installment.account_id != counterpart.account_id:
            return
        (counterpart + installment).with_context(
            **self._boleto_reconcile_context(installment)
        ).reconcile()

    def _boleto_portal_has_pdf(self):
        """Whether the portal offers the PDF of this charge."""
        self.ensure_one()
        return bool(self.boleto_pdf)

    def _boleto_portal_pdf(self):
        """PDF of this charge for the portal (base64), or False."""
        self.ensure_one()
        return self.boleto_pdf

    def _boleto_installment_residual(self, installment=None):
        """Open amount of the installment in the currency of the transaction."""
        self.ensure_one()
        installment = installment or self.move_line_id
        if installment.currency_id == self.currency_id:
            return installment.amount_residual_currency
        return installment.amount_residual

    def _boleto_reconcile_context(self, installment=None):
        """Context to reconcile a line in the currency of the transaction with
        the installment.

        Core converts a line in the company currency to the currency of the
        installment at the rate of its own date, so a charge in reais paid in full
        would leave part of an installment in another currency open. The rate of
        the open amounts of the installment (the rate of the invoice, at which the
        charge was issued) settles exactly the open amount it was issued for.
        """
        self.ensure_one()
        installment = installment or self.move_line_id
        company_currency = installment.company_currency_id
        if (
            self.currency_id != company_currency
            or installment.currency_id == company_currency
            or company_currency.is_zero(installment.amount_residual)
            or installment.currency_id.is_zero(installment.amount_residual_currency)
        ):
            return {}
        return {
            "forced_rate_from_register_payment": abs(
                installment.amount_residual_currency / installment.amount_residual
            )
        }

    def _boleto_paid_date(self):
        """Day the customer paid; providers that report it override this."""
        self.ensure_one()
        return fields.Date.context_today(self)

    def _boleto_payment_mode(self):
        self.ensure_one()
        return (
            self.move_line_id.move_id.payment_mode_id
            or self.invoice_ids[:1].payment_mode_id
        )

    def _boleto_core_early_discount_applies(self):
        """Core already writes off the early payment discount of the invoice."""
        self.ensure_one()
        currency = self.currency_id
        for invoice in self.invoice_ids.filtered(lambda m: m.state == "posted"):
            values = invoice._get_invoice_next_payment_values()
            if values.get("installment_state") == "epd" and currency.is_zero(
                self.amount - values["amount_due"]
            ):
                return True
        return False

    def _boleto_max_interest(self, installment, paid_date):
        """Most the bank may charge on the installment for paying after the due date.

        The penalty plus the monthly interest, counting every started month: banks
        differ in pro rata and in rounding, so this is a ceiling for the excess,
        not the exact charge.
        """
        self.ensure_one()
        mode = self._boleto_payment_mode()
        due_date = self.due_date or installment.date_maturity
        if not due_date or paid_date <= due_date:
            return 0.0
        penalty = self.boleto_penalty or mode.payment_boleto_penalty
        interest = self.boleto_interest or mode.payment_boleto_interest
        months = -(-(paid_date - due_date).days // 30)
        base = installment.amount_residual_currency
        return float_round(
            base * (penalty + interest * months),
            precision_rounding=self.currency_id.rounding,
        )

    def _boleto_max_discount(self, installment, paid_date):
        """Discount the payment term grants to this installment on the paid date."""
        self.ensure_one()
        if not installment.discount_date or paid_date > installment.discount_date:
            return 0.0
        if not installment.amount_currency:
            return 0.0
        discount = installment.amount_currency - installment.discount_amount_currency
        share = installment.amount_residual_currency / installment.amount_currency
        return float_round(
            discount * share, precision_rounding=self.currency_id.rounding
        )

    def _boleto_write_off_line(self, name, account, amount):
        """Write-off line of the payment: `amount` > 0 is a debit (discount)."""
        self.ensure_one()
        company = self.company_id
        return {
            "name": name,
            "account_id": account.id,
            "partner_id": self.partner_id.commercial_partner_id.id,
            "currency_id": self.currency_id.id,
            "amount_currency": amount,
            "balance": self.currency_id._convert(
                amount, company.currency_id, company, fields.Date.context_today(self)
            ),
        }

    def _boleto_settlement_write_off_vals(self):
        """Write-off lines for a paid amount that differs from the installment.

        More than the installment, within the charges of the title (penalty and
        interest): the excess is interest received. Less, within the early payment
        discount of the term: the difference is a granted discount. Any other
        difference is not adjusted: it stays open on the invoice.
        """
        self.ensure_one()
        installment = self.move_line_id
        currency = self.currency_id
        if (
            installment.reconciled
            or installment.currency_id != currency
            or self._boleto_core_early_discount_applies()
        ):
            return []
        difference = currency.round(self.amount - installment.amount_residual_currency)
        if currency.is_zero(difference):
            return []
        paid_date = self._boleto_paid_date()
        mode = self._boleto_payment_mode()
        label = self.reference or ""
        if difference > 0:
            account = mode.boleto_interest_account_id
            ceiling = self._boleto_max_interest(installment, paid_date)
            if account and currency.compare_amounts(difference, ceiling) <= 0:
                name = _("Interest received: %s", label)
                return [self._boleto_write_off_line(name, account, -difference)]
            return []
        account = (
            mode.boleto_discount_account_id
            or self.company_id.account_journal_early_pay_discount_loss_account_id
        )
        ceiling = self._boleto_max_discount(installment, paid_date)
        if account and currency.compare_amounts(-difference, ceiling) <= 0:
            name = _("Discount granted: %s", label)
            return [self._boleto_write_off_line(name, account, -difference)]
        return []

    def _boleto_digitable_line_display(self):
        """The digitable line grouped as printed on the boleto, for reading.

        47 digits (bank boleto): AAAAA.AAAAA BBBBB.BBBBBB CCCCC.CCCCCC D EEEE...;
        48 digits (collection slip): four blocks of 12. Anything else is kept as is.
        """
        self.ensure_one()
        digits = "".join(c for c in self.digitable_line or "" if c.isdigit())
        if len(digits) == 47:
            return (
                f"{digits[0:5]}.{digits[5:10]} {digits[10:15]}.{digits[15:21]} "
                f"{digits[21:26]}.{digits[26:32]} {digits[32]} {digits[33:]}"
            )
        if len(digits) == 48:
            return " ".join(digits[i : i + 12] for i in range(0, 48, 12))
        return self.digitable_line or ""

    def _boleto_is_overdue(self):
        """Open and past the due date, counted in the payer's day.

        The portal runs as the public or a technical user, whose timezone says
        nothing about the payer: an installment due today would read as overdue
        in the Brazilian evening.
        """
        self.ensure_one()
        if self.state == "done" or not self.due_date:
            return False
        tz = self.partner_id.tz or self.company_id.partner_id.tz or "America/Sao_Paulo"
        return self.due_date < fields.Date.context_today(self.with_context(tz=tz))

    def _boleto_pix_qr_url(self, size=400):
        """URL of the Pix QR code image, drawn by the public barcode route."""
        self.ensure_one()
        if not self.pix_copia_cola:
            return ""
        return (
            f"/report/barcode/?barcode_type=QR&value={quote_plus(self.pix_copia_cola)}"
            f"&width={size}&height={size}"
        )

    def generate_boleto(self):
        raise NotImplementedError

    def _update_transaction_with_boleto_info(self, boleto_response):
        raise NotImplementedError

    def _prepare_transaction_boleto_info(self, boleto_response):
        return {
            "our_number": "",
            "digitable_line": "",
            "barcode": "",
            "boleto_pdf": "",
        }
