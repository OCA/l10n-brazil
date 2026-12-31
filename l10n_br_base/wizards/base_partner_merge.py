# Copyright 2026 Edison Krause dos Santos <edison@falker.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, models


class BasePartnerMergeAutomaticWizard(models.TransientModel):
    _inherit = "base.partner.merge.automatic.wizard"

    @api.model
    def _update_values(self, src_partners, dst_partner):
        # Sources still exist when core writes the destination's values. Allow
        # consolidating duplicates here, including part of a larger group.
        return super()._update_values(
            src_partners, dst_partner.with_context(allow_vat_duplicate=True)
        )
