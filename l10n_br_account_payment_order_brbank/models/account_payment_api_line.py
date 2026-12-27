# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models

from .account_payment_api_batch import _barcode


class AccountPaymentApiLine(models.Model):
    _inherit = "account.payment.api.line"

    def _api_statement_codes(self):
        """A boleto shows in the statement with its barcode."""
        codes = super()._api_statement_codes()
        return (codes | {_barcode(self.payment_line_id)}) - {None}
