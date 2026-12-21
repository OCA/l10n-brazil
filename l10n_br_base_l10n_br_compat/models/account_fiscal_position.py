# Copyright (C) 2026 - TODAY Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import api, models

from odoo.addons.l10n_br.models.account_fiscal_position import (
    AccountFiscalPosition as CoreBrAccountFiscalPosition,
)


class AccountFiscalPosition(models.Model):
    _inherit = "account.fiscal.position"

    @api.model
    def _get_fiscal_position(self, partner, delivery=None):
        """Keep standard fiscal positions with the OCA fiscal engine.

        Core l10n_br replaces the standard Domestic / Foreign Trade selection
        for Brazilian addresses with a search on its own l10n_br_fp_type. The
        OCA chart does not carry that field, so every selection returns empty
        and generic taxes are not mapped. Skip only that core override and
        resume the super chain after it when the OCA fiscal engine is present.
        """
        if "l10n_br_fiscal.operation" in self.env:
            return super(CoreBrAccountFiscalPosition, self)._get_fiscal_position(
                partner, delivery=delivery
            )
        return super()._get_fiscal_position(partner, delivery=delivery)
