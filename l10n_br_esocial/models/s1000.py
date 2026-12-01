# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtInfoEmpregador.xsd
from odoo import api

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1000"
_company_fields1000 = {
    "esocial1000_tpInsc": "esocial_tp_insc",
}


class Esocial1000(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Informações do Empregador/Contribuinte/Órgão Público"""

    _name = "l10n_br_esocial.event.1000"
    _description = "S-1000 Informações do Empregador/Contribuinte/Órgão Público"

    _inherit = ["esocial.1000.esocial1000", "l10n_br_esocial.event.mixin"]

    _esocial1000_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_info_empregador"
    )
    _esocial1000_stacking_mixin = "esocial.1000.esocial1000"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1000_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_info_empregador"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1000":
            return "S-1000 Informações do Empregador/Contribuinte/Órgão Público"
        return super()._get_spec_view_page_title(spec_prefix)

    @api.onchange("company_id")
    def _onchange_company_id(self):
        """Prefill the employer inscription: the CNPJ root, per the leiaute."""
        self._esocial_fill_from(self.company_id, _company_fields1000)
        if not self.esocial1000_nrInsc:
            self.esocial1000_nrInsc = self._esocial_employer_inscription()
