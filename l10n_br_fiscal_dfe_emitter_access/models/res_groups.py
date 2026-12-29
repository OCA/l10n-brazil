# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


class ResGroups(models.Model):
    _inherit = "res.groups"

    def write(self, vals):
        result = super().write(vals)
        if {"users", "implied_ids"} & set(vals):
            # Implied membership is written with SQL, so the user hook
            # does not always run. Record-rule domains are cached by uid.
            self.env.registry.clear_cache()
        return result
