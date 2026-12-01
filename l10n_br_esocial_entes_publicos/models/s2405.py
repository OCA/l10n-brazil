# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtCdBenefAlt.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2405"


class Esocial2405(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Cadastro de Beneficiário - Entes Públicos - Alteração"""

    _name = "l10n_br_esocial.event.2405"
    _description = "S-2405 Cadastro de Beneficiário - Entes Públicos - Alteração"

    _inherit = ["esocial.2405.esocial2405", "l10n_br_esocial.event.mixin"]

    _esocial2405_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_cd_benef_alt"
    )
    _esocial2405_stacking_mixin = "esocial.2405.esocial2405"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2405_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_cd_benef_alt"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2405":
            return "S-2405 Cadastro de Beneficiário - Entes Públicos - Alteração"
        return super()._get_spec_view_page_title(spec_prefix)
