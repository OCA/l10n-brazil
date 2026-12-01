# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtToxic.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2221"


class Esocial2221(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Exame Toxicológico do Motorista Profissional Empregado"""

    _name = "l10n_br_esocial.event.2221"
    _description = "S-2221 Exame Toxicológico do Motorista Profissional Empregado"

    _inherit = ["esocial.2221.esocial2221", "l10n_br_esocial.event.mixin"]

    _esocial2221_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_toxic"
    )
    _esocial2221_stacking_mixin = "esocial.2221.esocial2221"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2221_binding_module = "esociallib.esocial.bindings.v_s_01_03_00.evt_toxic"

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2221":
            return "S-2221 Exame Toxicológico do Motorista Profissional Empregado"
        return super()._get_spec_view_page_title(spec_prefix)
