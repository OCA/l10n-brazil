# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtRmnRPPS.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1202"


class Esocial1202(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Remuneração de Servidor vinculado ao Regime Próprio de Previd. Social"""

    _name = "l10n_br_esocial.event.1202"
    _description = (
        "S-1202 Remuneração de Servidor vinculado ao Regime Próprio de Previd. Social"
    )

    _inherit = ["esocial.1202.esocial1202", "l10n_br_esocial.event.mixin"]

    _esocial1202_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_rmn_rpps"
    )
    _esocial1202_stacking_mixin = "esocial.1202.esocial1202"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1202_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_rmn_rpps"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1202":
            return "S-1202 Remuneração de Servidor vinculado ao Regime Próprio de…"
        return super()._get_spec_view_page_title(spec_prefix)
