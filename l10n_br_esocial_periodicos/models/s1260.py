# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtComProd.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1260"


class Esocial1260(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Comercialização da Produção Rural Pessoa Física"""

    _name = "l10n_br_esocial.event.1260"
    _description = "S-1260 Comercialização da Produção Rural Pessoa Física"

    _inherit = ["esocial.1260.esocial1260", "l10n_br_esocial.event.mixin"]

    _esocial1260_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_com_prod"
    )
    _esocial1260_stacking_mixin = "esocial.1260.esocial1260"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1260_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_com_prod"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1260":
            return "S-1260 Comercialização da Produção Rural Pessoa Física"
        return super()._get_spec_view_page_title(spec_prefix)
