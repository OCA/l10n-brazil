# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo import fields, models


class FiscalDocumentLine(models.Model):
    _inherit = "l10n_br_fiscal.document.line"

    fiscal_review = fields.Boolean(
        string="Requires Fiscal Review",
        copy=False,
        help="Set when the line was imported with missing or placeholder "
        "master data and must be reviewed by a fiscal manager.",
    )

    def _l10n_br_fiscal_flag_placeholders(self):
        """Flag the lines whose product points to the import placeholder, so a
        fiscal manager reviews them. Called right after an import."""
        placeholder = self.env["product.product"]._spec_import_placeholder_id()
        if not placeholder:
            return
        for line in self:
            if line.product_id.id == placeholder and not line.fiscal_review:
                line.fiscal_review = True
