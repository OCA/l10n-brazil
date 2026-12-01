# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtContProc.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2501"


class Esocial2501(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Informações de Tributos Decorrentes de Processo Trabalhista"""

    _name = "l10n_br_esocial.event.2501"
    _description = "S-2501 Informações de Tributos Decorrentes de Processo Trabalhista"

    _inherit = ["esocial.2501.esocial2501", "l10n_br_esocial.event.mixin"]

    _esocial2501_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_cont_proc"
    )
    _esocial2501_stacking_mixin = "esocial.2501.esocial2501"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2501_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_cont_proc"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2501":
            return "S-2501 Informações de Tributos Decorrentes de Processo Trabalhista"
        return super()._get_spec_view_page_title(spec_prefix)
