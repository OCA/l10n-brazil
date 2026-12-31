# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import base64

from odoo import fields, models


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    pix_valid_until = fields.Date(
        readonly=True,
        copy=False,
        help="Last day the Pix QR code of this transaction can be paid. The due "
        "date of an installment stays in Due Date.",
    )

    def _l10n_br_payment_payer_data(self):
        self.ensure_one()
        return self.partner_id._l10n_br_payment_payer_data()

    def _l10n_br_payment_amount_cents(self, amount=None):
        """The amount the gateway charges, in cents: what the payer pays."""
        self.ensure_one()
        value = self.amount_charged if amount is None else amount
        return int(round(value * 100))

    def _l10n_br_set_pix(self, copia_cola, txid=None, expiration=None):
        """Record the Pix charge the gateway issued for this transaction, so the
        payer sees it on the status page, the order and the invoice portal."""
        self.ensure_one()
        valid_until = fields.Date.to_date(expiration) if expiration else False
        values = {
            "is_boleto_payment": True,
            "pix_copia_cola": copia_cola,
            "txid": txid or self.txid,
            "pix_valid_until": valid_until,
        }
        # The due date of an invoice installment is not the life of the QR code.
        if not self.due_date and valid_until:
            values["due_date"] = valid_until
        self.write(values)

    def _l10n_br_set_boleto(
        self, digitable_line, barcode=None, our_number=None, due_date=None, pdf=None
    ):
        """Record the boleto the gateway issued for this transaction.

        :param bytes pdf: The PDF of the boleto, when the gateway returns it.
        """
        self.ensure_one()
        values = {
            "is_boleto_payment": True,
            "digitable_line": digitable_line,
            "barcode": barcode or self.barcode,
            "our_number": our_number or self.our_number,
            "due_date": fields.Date.to_date(due_date) if due_date else self.due_date,
        }
        if pdf:
            values["boleto_pdf"] = base64.b64encode(pdf)
        self.write(values)

    def _l10n_br_shows_payment_instructions(self):
        """Whether the status page shows how to pay: a Pix or boleto still open."""
        self.ensure_one()
        return bool(
            self.state in ("pending", "authorized")
            and (self.pix_copia_cola or self.digitable_line)
        )
