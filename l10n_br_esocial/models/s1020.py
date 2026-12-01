# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtTabLotacao.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1020"


class Esocial1020(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Tabela de Lotações Tributárias"""

    _name = "l10n_br_esocial.event.1020"
    _description = "S-1020 Tabela de Lotações Tributárias"

    _inherit = ["esocial.1020.esocial1020", "l10n_br_esocial.event.mixin"]

    _esocial1020_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_tab_lotacao"
    )
    _esocial1020_stacking_mixin = "esocial.1020.esocial1020"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1020_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_tab_lotacao"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1020":
            return "S-1020 Tabela de Lotações Tributárias"
        return super()._get_spec_view_page_title(spec_prefix)
