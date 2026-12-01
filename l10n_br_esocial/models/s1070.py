# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtTabProcesso.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1070"


class Esocial1070(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Tabela de Processos Administrativos/Judiciais"""

    _name = "l10n_br_esocial.event.1070"
    _description = "S-1070 Tabela de Processos Administrativos/Judiciais"

    _inherit = ["esocial.1070.esocial1070", "l10n_br_esocial.event.mixin"]

    _esocial1070_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_tab_processo"
    )
    _esocial1070_stacking_mixin = "esocial.1070.esocial1070"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1070_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_tab_processo"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1070":
            return "S-1070 Tabela de Processos Administrativos/Judiciais"
        return super()._get_spec_view_page_title(spec_prefix)
