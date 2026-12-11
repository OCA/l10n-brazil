# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo import fields, models


class ResPartner(models.Model):
    _inherit = "res.partner"

    fiscal_review = fields.Boolean(
        string="Requires Fiscal Review",
        copy=False,
        help="Set when the partner was created on the fly during a fiscal "
        "document import and must be reviewed by a fiscal manager.",
    )
