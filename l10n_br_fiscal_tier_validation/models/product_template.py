# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo import fields, models


class ProductTemplate(models.Model):
    _name = "product.template"
    _inherit = ["product.template", "tier.validation"]

    _tier_validation_manual_config = True

    fiscal_import_review = fields.Boolean(
        string="Requires Fiscal Review",
        copy=False,
        help="Set when the product is created from a fiscal document import "
        "and must be reviewed by a fiscal manager.",
    )

    def _check_state_from_condition(self):
        # product.template has no lifecycle state; a review is only requested
        # from the import hook, gated by the tier definition domain on
        # ``fiscal_import_review``.
        return True
