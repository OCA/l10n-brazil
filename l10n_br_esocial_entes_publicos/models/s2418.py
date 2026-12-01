# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtReativBen.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2418"


class Esocial2418(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Reativação de Benefício - Entes Públicos"""

    _name = "l10n_br_esocial.event.2418"
    _description = "S-2418 Reativação de Benefício - Entes Públicos"

    _inherit = ["esocial.2418.esocial2418", "l10n_br_esocial.event.mixin"]

    _esocial2418_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_reativ_ben"
    )
    _esocial2418_stacking_mixin = "esocial.2418.esocial2418"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2418_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_reativ_ben"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2418":
            return "S-2418 Reativação de Benefício - Entes Públicos"
        return super()._get_spec_view_page_title(spec_prefix)
