# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class BankConnectionSyncStatus(models.Model):
    _inherit = "l10n_br_bank_connection.sync_status"

    domain = fields.Selection(
        selection_add=[("statement", "Bank Statement")],
        ondelete={"statement": "cascade"},
    )
