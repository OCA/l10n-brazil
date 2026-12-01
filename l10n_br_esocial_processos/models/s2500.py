# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtProcTrab.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2500"


class Esocial2500(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Processo Trabalhista"""

    _name = "l10n_br_esocial.event.2500"
    _description = "S-2500 Processo Trabalhista"

    _inherit = ["esocial.2500.esocial2500", "l10n_br_esocial.event.mixin"]

    _esocial2500_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_proc_trab"
    )
    _esocial2500_stacking_mixin = "esocial.2500.esocial2500"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2500_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_proc_trab"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2500":
            return "S-2500 Processo Trabalhista"
        return super()._get_spec_view_page_title(spec_prefix)
