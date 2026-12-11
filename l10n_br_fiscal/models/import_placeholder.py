# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo import models


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _spec_import_get_placeholder(self):
        """Placeholder partner used when a partner cannot be created during an
        import (spec_driven_model 'placeholder' create-policy action)."""
        partner = self.env.ref(
            "l10n_br_fiscal.import_placeholder_partner", raise_if_not_found=False
        )
        return partner.id if partner else False


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _spec_import_get_placeholder(self):
        """Placeholder product used when a product cannot be created during an
        import. The placeholder is a product.template; return its variant."""
        template = self.env.ref(
            "l10n_br_fiscal.import_placeholder_product", raise_if_not_found=False
        )
        return template.product_variant_id.id if template else False
