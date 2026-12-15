# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo import models


class TaxDefinition(models.Model):
    """Align the existing draft/review/approved lifecycle of the fiscal tax
    definition with tier validation: a record in draft or review must be
    approved by the fiscal manager tier before it can be approved."""

    _name = "l10n_br_fiscal.tax.definition"
    _inherit = ["l10n_br_fiscal.tax.definition", "tier.validation"]

    _tier_validation_manual_config = True
    _state_field = "state"
    _state_from = ["draft", "review"]
    _state_to = ["approved"]
