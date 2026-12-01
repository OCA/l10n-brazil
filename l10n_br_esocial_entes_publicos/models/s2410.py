# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtCdBenIn.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2410"


class Esocial2410(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Cadastro de Benefício - Entes Públicos - Início"""

    _name = "l10n_br_esocial.event.2410"
    _description = "S-2410 Cadastro de Benefício - Entes Públicos - Início"

    _inherit = ["esocial.2410.esocial2410", "l10n_br_esocial.event.mixin"]

    _esocial2410_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_cd_ben_in"
    )
    _esocial2410_stacking_mixin = "esocial.2410.esocial2410"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2410_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_cd_ben_in"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2410":
            return "S-2410 Cadastro de Benefício - Entes Públicos - Início"
        return super()._get_spec_view_page_title(spec_prefix)
