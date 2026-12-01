# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtReabreEvPer.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1298"


class Esocial1298(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Reabertura dos Eventos Periódicos"""

    _name = "l10n_br_esocial.event.1298"
    _description = "S-1298 Reabertura dos Eventos Periódicos"

    _inherit = ["esocial.1298.esocial1298", "l10n_br_esocial.event.mixin"]

    _esocial1298_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_reabre_ev_per"
    )
    _esocial1298_stacking_mixin = "esocial.1298.esocial1298"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1298_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_reabre_ev_per"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1298":
            return "S-1298 Reabertura dos Eventos Periódicos"
        return super()._get_spec_view_page_title(spec_prefix)
