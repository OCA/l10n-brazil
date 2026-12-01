# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtAltCadastral.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2205"


class Esocial2205(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Alteração de Dados Cadastrais do Trabalhador"""

    _name = "l10n_br_esocial.event.2205"
    _description = "S-2205 Alteração de Dados Cadastrais do Trabalhador"

    _inherit = ["esocial.2205.esocial2205", "l10n_br_esocial.event.mixin"]

    _esocial2205_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_alt_cadastral"
    )
    _esocial2205_stacking_mixin = "esocial.2205.esocial2205"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2205_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_alt_cadastral"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2205":
            return "S-2205 Alteração de Dados Cadastrais do Trabalhador"
        return super()._get_spec_view_page_title(spec_prefix)
