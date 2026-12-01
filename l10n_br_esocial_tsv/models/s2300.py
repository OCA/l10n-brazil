# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtTSVInicio.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2300"


class Esocial2300(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Trabalhador Sem Vínculo de Emprego/Estatutário - Início"""

    _name = "l10n_br_esocial.event.2300"
    _description = "S-2300 Trabalhador Sem Vínculo de Emprego/Estatutário - Início"

    _inherit = ["esocial.2300.esocial2300", "l10n_br_esocial.event.mixin"]

    _esocial2300_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_tsv_inicio"
    )
    _esocial2300_stacking_mixin = "esocial.2300.esocial2300"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2300_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_tsv_inicio"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2300":
            return "S-2300 Trabalhador Sem Vínculo de Emprego/Estatutário - Início"
        return super()._get_spec_view_page_title(spec_prefix)
