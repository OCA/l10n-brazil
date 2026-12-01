# Copyright (C) 2010-2012  Renato Lima (Akretion)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import api, fields, models


class FormatAddressMixin(models.AbstractModel):
    _inherit = "format.address.mixin"

    # Search button of unsaved records: it fills the form through the onchange
    zip_search_trigger = fields.Boolean(string="Search ZIP", store=False)

    def zip_search(self):
        self.ensure_one()
        return self.env["l10n_br.zip"].zip_search(self)

    @api.onchange("zip_search_trigger")
    def _onchange_zip_search_trigger(self):
        if not self.zip_search_trigger:
            return
        self.zip_search_trigger = False
        zips = self.env["l10n_br.zip"]._search_zips(self)
        if len(zips) > 1:
            return {
                "warning": {
                    "title": self.env._("ZIP Search"),
                    "message": self.env._(
                        "More than one ZIP code was found. Save the record and"
                        " search again to choose one."
                    ),
                }
            }
        if zips:
            self.update(zips.set_result())

    def _view_get_address(self, arch):
        # Clears the model reference in the inherited views.
        address_view_id = self.env.company.country_id.address_view_id.sudo()
        for rec in address_view_id.inherit_children_ids:
            if rec.model != self._name:
                rec.model = None
        return super()._view_get_address(arch)
