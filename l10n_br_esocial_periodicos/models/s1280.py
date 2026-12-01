# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtInfoComplPer.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1280"


class Esocial1280(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Informações Complementares aos Eventos Periódicos"""

    _name = "l10n_br_esocial.event.1280"
    _description = "S-1280 Informações Complementares aos Eventos Periódicos"

    _inherit = ["esocial.1280.esocial1280", "l10n_br_esocial.event.mixin"]

    _esocial1280_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_info_compl_per"
    )
    _esocial1280_stacking_mixin = "esocial.1280.esocial1280"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1280_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_info_compl_per"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1280":
            return "S-1280 Informações Complementares aos Eventos Periódicos"
        return super()._get_spec_view_page_title(spec_prefix)
