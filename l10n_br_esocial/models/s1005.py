# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtTabEstab.xsd
from odoo import api, fields

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1005"
_company_fields1005 = {
    "esocial1005_nrInsc": "vat",
    "esocial1005_tpInsc": "esocial_tp_insc",
}


class Esocial1005(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Tabela de Estabelecimentos, Obras ou Unidades de Órgãos Públicos"""

    _name = "l10n_br_esocial.event.1005"
    _description = (
        "S-1005 Tabela de Estabelecimentos, Obras ou Unidades de Órgãos Públicos"
    )

    _inherit = ["esocial.1005.esocial1005", "l10n_br_esocial.event.mixin"]

    _esocial1005_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_tab_estab"
    )
    _esocial1005_stacking_mixin = "esocial.1005.esocial1005"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1005_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_tab_estab"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1005":
            return "S-1005 Tabela de Estabelecimentos, Obras ou Unidades de Órgãos…"
        return super()._get_spec_view_page_title(spec_prefix)

    @api.onchange("company_id")
    def _onchange_company_id(self):
        """Prefill the inscription from the company of the event."""
        self._esocial_fill_from(self.company_id, _company_fields1005)

    establishment_company_id = fields.Many2one(
        "res.company",
        string="Estabelecimento",
        help="Filial declarada neste evento. Vazio: a própria empresa do evento.",
    )

    @api.onchange("establishment_company_id")
    def _onchange_establishment_company_id(self):
        self._esocial_fill_from(
            self.establishment_company_id or self.company_id, _company_fields1005
        )
