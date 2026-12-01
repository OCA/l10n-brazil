# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtBenPrRP.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1207"


class Esocial1207(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Benefícios - Entes Públicos"""

    _name = "l10n_br_esocial.event.1207"
    _description = "S-1207 Benefícios - Entes Públicos"

    _inherit = ["esocial.1207.esocial1207", "l10n_br_esocial.event.mixin"]

    _esocial1207_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_ben_pr_rp"
    )
    _esocial1207_stacking_mixin = "esocial.1207.esocial1207"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1207_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_ben_pr_rp"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1207":
            return "S-1207 Benefícios - Entes Públicos"
        return super()._get_spec_view_page_title(spec_prefix)
