# Copyright 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    import_auto_post = fields.Boolean(
        string="Post Imported Vendor Bills",
        default=False,
        help="Post the vendor bill produced by the fiscal document import.\n"
        "Off by default on purpose: an imported document may still need a human "
        "look at its fiscal data before it becomes an accounting entry, and "
        "posting is not reversible in the same way a draft is.\n"
        "When the warehouse automation of stock_picking_bill_matching is also "
        "enabled (match the referenced receipts on post), this flag alone gives "
        "the whole chain: import, post, match.",
    )
