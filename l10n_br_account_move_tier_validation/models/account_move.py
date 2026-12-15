# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _l10n_br_fiscal_import_flag_validation(self):
        """Request a tier validation on the bill built from an imported fiscal
        document. ``request_validation`` is provided by
        ``account_move_tier_validation`` (a dependency of this module)."""
        self.request_validation()
        return super()._l10n_br_fiscal_import_flag_validation()
