# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtMonit.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2220"


class Esocial2220(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Monitoramento da Saúde do Trabalhador"""

    _name = "l10n_br_esocial.event.2220"
    _description = "S-2220 Monitoramento da Saúde do Trabalhador"

    _inherit = ["esocial.2220.esocial2220", "l10n_br_esocial.event.mixin"]

    _esocial2220_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_monit"
    )
    _esocial2220_stacking_mixin = "esocial.2220.esocial2220"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2220_binding_module = "esociallib.esocial.bindings.v_s_01_03_00.evt_monit"

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2220":
            return "S-2220 Monitoramento da Saúde do Trabalhador"
        return super()._get_spec_view_page_title(spec_prefix)
