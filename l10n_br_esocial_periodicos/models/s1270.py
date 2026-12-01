# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtContratAvNP.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1270"


class Esocial1270(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Contratação de Trabalhadores Avulsos Não Portuários"""

    _name = "l10n_br_esocial.event.1270"
    _description = "S-1270 Contratação de Trabalhadores Avulsos Não Portuários"

    _inherit = ["esocial.1270.esocial1270", "l10n_br_esocial.event.mixin"]

    _esocial1270_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_contrat_av_np"
    )
    _esocial1270_stacking_mixin = "esocial.1270.esocial1270"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1270_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_contrat_av_np"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1270":
            return "S-1270 Contratação de Trabalhadores Avulsos Não Portuários"
        return super()._get_spec_view_page_title(spec_prefix)
