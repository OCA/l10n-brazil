# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtExpRisco.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2240"


class Esocial2240(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Condições Ambientais do Trabalho - Agentes Nocivos"""

    _name = "l10n_br_esocial.event.2240"
    _description = "S-2240 Condições Ambientais do Trabalho - Agentes Nocivos"

    _inherit = ["esocial.2240.esocial2240", "l10n_br_esocial.event.mixin"]

    _esocial2240_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_exp_risco"
    )
    _esocial2240_stacking_mixin = "esocial.2240.esocial2240"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2240_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_exp_risco"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2240":
            return "S-2240 Condições Ambientais do Trabalho - Agentes Nocivos"
        return super()._get_spec_view_page_title(spec_prefix)
