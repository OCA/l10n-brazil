# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtTSVTermino.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2399"


class Esocial2399(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Trabalhador Sem Vínculo de Emprego/Estatutário - Término"""

    _name = "l10n_br_esocial.event.2399"
    _description = "S-2399 Trabalhador Sem Vínculo de Emprego/Estatutário - Término"

    _inherit = ["esocial.2399.esocial2399", "l10n_br_esocial.event.mixin"]

    _esocial2399_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_tsv_termino"
    )
    _esocial2399_stacking_mixin = "esocial.2399.esocial2399"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2399_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_tsv_termino"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2399":
            return "S-2399 Trabalhador Sem Vínculo de Emprego/Estatutário - Término"
        return super()._get_spec_view_page_title(spec_prefix)
