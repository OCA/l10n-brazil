# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    dfe_document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.document",
        string="DF-e Document",
        copy=False,
        index=True,
        ondelete="set null",
        help="Inbox document this order was generated from.",
    )
