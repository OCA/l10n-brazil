# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The hub hook scans every ``l10n_br_esocial.event.*`` model, so the family
module only has to run it again: the events generated here get their default
views and their nested tables the same way the hub ones do."""

from odoo.addons.l10n_br_esocial.hooks import post_init_hook

__all__ = ["post_init_hook"]
