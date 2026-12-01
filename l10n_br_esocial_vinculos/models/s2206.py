# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtAltContratual.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2206"


class Esocial2206(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Alteração de Contrato de Trabalho/Relação Estatutária"""

    _name = "l10n_br_esocial.event.2206"
    _description = "S-2206 Alteração de Contrato de Trabalho/Relação Estatutária"

    _inherit = ["esocial.2206.esocial2206", "l10n_br_esocial.event.mixin"]

    _esocial2206_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_alt_contratual"
    )
    _esocial2206_stacking_mixin = "esocial.2206.esocial2206"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2206_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_alt_contratual"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2206":
            return "S-2206 Alteração de Contrato de Trabalho/Relação Estatutária"
        return super()._get_spec_view_page_title(spec_prefix)
