# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtExclusao.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "3000"


class Esocial3000(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Exclusão de Eventos"""

    _name = "l10n_br_esocial.event.3000"
    _description = "S-3000 Exclusão de Eventos"

    _inherit = ["esocial.3000.esocial3000", "l10n_br_esocial.event.mixin"]

    _esocial3000_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_exclusao"
    )
    _esocial3000_stacking_mixin = "esocial.3000.esocial3000"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial3000_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_exclusao"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial3000":
            return "S-3000 Exclusão de Eventos"
        return super()._get_spec_view_page_title(spec_prefix)
