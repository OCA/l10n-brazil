# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtConsolidContProc.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2555"


class Esocial2555(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Solicitação de Consolidação das Informações de Tributos…"""

    _name = "l10n_br_esocial.event.2555"
    _description = "S-2555 Solicitação de Consolidação das Informações de Tributos Decorrentes de Processo Trabalhista"  # noqa: E501

    _inherit = ["esocial.2555.esocial2555", "l10n_br_esocial.event.mixin"]

    _esocial2555_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_consolid_cont_proc"
    )
    _esocial2555_stacking_mixin = "esocial.2555.esocial2555"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2555_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_consolid_cont_proc"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2555":
            return "S-2555 Solicitação de Consolidação das Informações de Tributos…"
        return super()._get_spec_view_page_title(spec_prefix)
