# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).

from odoo import fields, models


class EsocialSpecMixin(models.AbstractModel):
    _description = "Abstract Model"
    _name = "spec.mixin.esocial"

    # Modules that consume the eSocial spec models set these on their own
    # document model when the import/export layer lands (one binding module per
    # event, e.g. esociallib.esocial.bindings.v_s_01_03_00.evt_admissao).

    brl_currency_id = fields.Many2one(
        comodel_name="res.currency",
        string="Moeda",
        compute="_compute_brl_currency_id",
        default=lambda self: self.env.ref("base.BRL"),
    )

    def _compute_brl_currency_id(self):
        # batch assignment: same value for every record, avoids a Python loop
        self.brl_currency_id = self.env.ref("base.BRL")

    def _valid_field_parameter(self, field, name):
        if name in (
            "xsd_type",
            "xsd_required",
            "choice",
            "xsd_implicit",
            "xsd_choice_required",
        ):
            return True
        return super()._valid_field_parameter(field, name)
