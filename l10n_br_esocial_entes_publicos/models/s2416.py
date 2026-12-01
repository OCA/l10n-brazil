# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtCdBenAlt.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2416"


class Esocial2416(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Cadastro de Benefício - Entes Públicos - Alteração"""

    _name = "l10n_br_esocial.event.2416"
    _description = "S-2416 Cadastro de Benefício - Entes Públicos - Alteração"

    _inherit = ["esocial.2416.esocial2416", "l10n_br_esocial.event.mixin"]

    _esocial2416_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_cd_ben_alt"
    )
    _esocial2416_stacking_mixin = "esocial.2416.esocial2416"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2416_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_cd_ben_alt"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2416":
            return "S-2416 Cadastro de Benefício - Entes Públicos - Alteração"
        return super()._get_spec_view_page_title(spec_prefix)
