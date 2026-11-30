# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, fields, models
from odoo.exceptions import UserError

from .account_payment_api_batch import _destination_hash, _kind


class AccountPaymentLine(models.Model):
    _inherit = "account.payment.line"

    pix_copy_paste = fields.Char(string="Pix Copy and Paste", copy=False)
    brbank_destination_hash = fields.Char(
        copy=False,
        readonly=True,
        help="Fingerprint of the destination (Pix key, bank account, barcode, "
        "document and amount) when the order was confirmed. The send refuses the "
        "line if the destination changed since.",
    )

    def draft2open_payment_line_check(self):
        res = super().draft2open_payment_line_check()
        for line in self.filtered(
            lambda x: x.order_id.payment_mode_id.api_provider == "brbank"
        ):
            line.brbank_destination_hash = line._brbank_destination_hash()
        return res

    def _brbank_destination_hash(self):
        self.ensure_one()
        if not self.date:
            # draft2open checks the lines before it sets their date; the date is
            # not part of the fingerprint and is rewritten right after.
            self.date = fields.Date.context_today(self)
        try:
            kind = _kind(self)
        except ValueError as error:
            raise UserError(
                _("Payment line %(line)s: %(error)s", line=self.name, error=error)
            ) from error
        payment = self.env["account.payment.api.batch"]._brbank_payment(self, kind, "0")
        return _destination_hash(payment)

    def _check_pix_transfer_type(self):
        """The code carries the receiver: no key or bank account is needed."""
        return super(
            AccountPaymentLine, self.filtered(lambda line: not line.pix_copy_paste)
        )._check_pix_transfer_type()
