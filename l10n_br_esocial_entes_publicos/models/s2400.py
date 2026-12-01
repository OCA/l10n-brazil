# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtCdBenefIn.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2400"


class Esocial2400(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Cadastro de Beneficiário - Entes Públicos - Início"""

    _name = "l10n_br_esocial.event.2400"
    _description = "S-2400 Cadastro de Beneficiário - Entes Públicos - Início"

    _inherit = ["esocial.2400.esocial2400", "l10n_br_esocial.event.mixin"]

    _esocial2400_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_cd_benef_in"
    )
    _esocial2400_stacking_mixin = "esocial.2400.esocial2400"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2400_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_cd_benef_in"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2400":
            return "S-2400 Cadastro de Beneficiário - Entes Públicos - Início"
        return super()._get_spec_view_page_title(spec_prefix)
