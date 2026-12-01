# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtTabRubrica.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1010"


class Esocial1010(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Tabela de Rubricas"""

    _name = "l10n_br_esocial.event.1010"
    _description = "S-1010 Tabela de Rubricas"

    _inherit = ["esocial.1010.esocial1010", "l10n_br_esocial.event.mixin"]

    _esocial1010_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_tab_rubrica"
    )
    _esocial1010_stacking_mixin = "esocial.1010.esocial1010"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1010_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_tab_rubrica"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1010":
            return "S-1010 Tabela de Rubricas"
        return super()._get_spec_view_page_title(spec_prefix)
