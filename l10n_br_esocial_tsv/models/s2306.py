# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtTSVAltContr.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2306"


class Esocial2306(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Trabalhador Sem Vínculo de Emprego/Estatutário - Alteração Contratual"""

    _name = "l10n_br_esocial.event.2306"
    _description = (
        "S-2306 Trabalhador Sem Vínculo de Emprego/Estatutário - Alteração Contratual"
    )

    _inherit = ["esocial.2306.esocial2306", "l10n_br_esocial.event.mixin"]

    _esocial2306_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_tsv_alt_contr"
    )
    _esocial2306_stacking_mixin = "esocial.2306.esocial2306"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2306_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_tsv_alt_contr"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2306":
            return "S-2306 Trabalhador Sem Vínculo de Emprego/Estatutário - Alteração…"
        return super()._get_spec_view_page_title(spec_prefix)
