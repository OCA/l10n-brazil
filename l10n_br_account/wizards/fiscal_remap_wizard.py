# Copyright 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import fields, models


class FiscalRemapWizard(models.TransientModel):
    _name = "l10n_br_account.fiscal.remap.wizard"
    _description = "Compute the taxes of draft invoices again"

    move_ids = fields.Many2many(
        comodel_name="account.move",
        default=lambda self: self.env.context.get("active_ids"),
    )

    document_date = fields.Datetime(
        string="Issue Date",
        required=True,
        default=fields.Datetime.now,
        help="The fiscal operation lines, CFOP and taxes are mapped again on the "
        "rules in force on this date, replacing the ones changed by hand.",
    )

    def action_remap(self):
        self.move_ids._remap_fiscal_lines(self.document_date)
