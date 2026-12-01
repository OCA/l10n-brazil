# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtCessao.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2231"


class Esocial2231(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Cessão/Exercício em Outro Órgão"""

    _name = "l10n_br_esocial.event.2231"
    _description = "S-2231 Cessão/Exercício em Outro Órgão"

    _inherit = ["esocial.2231.esocial2231", "l10n_br_esocial.event.mixin"]

    _esocial2231_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_cessao"
    )
    _esocial2231_stacking_mixin = "esocial.2231.esocial2231"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2231_binding_module = "esociallib.esocial.bindings.v_s_01_03_00.evt_cessao"

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2231":
            return "S-2231 Cessão/Exercício em Outro Órgão"
        return super()._get_spec_view_page_title(spec_prefix)
