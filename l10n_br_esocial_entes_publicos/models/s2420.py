# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtCdBenTerm.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2420"


class Esocial2420(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Cadastro de Benefício - Entes Públicos - Término"""

    _name = "l10n_br_esocial.event.2420"
    _description = "S-2420 Cadastro de Benefício - Entes Públicos - Término"

    _inherit = ["esocial.2420.esocial2420", "l10n_br_esocial.event.mixin"]

    _esocial2420_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_cd_ben_term"
    )
    _esocial2420_stacking_mixin = "esocial.2420.esocial2420"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2420_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_cd_ben_term"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2420":
            return "S-2420 Cadastro de Benefício - Entes Públicos - Término"
        return super()._get_spec_view_page_title(spec_prefix)
