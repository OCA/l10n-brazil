# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo import models


class ProductProduct(models.Model):
    _inherit = "product.product"

    def _spec_import_placeholder_id(self):
        """Placeholder product used when a product cannot be created during an
        import. The placeholder is a product.template; return its variant.

        ``active_test=False``: the placeholder is archived so it never matches
        a real search, but its variant stays resolvable for the many2one.
        """
        template = self.env.ref(
            "l10n_br_fiscal.import_placeholder_product", raise_if_not_found=False
        )
        if not template:
            return False
        return template.with_context(active_test=False).product_variant_id.id
