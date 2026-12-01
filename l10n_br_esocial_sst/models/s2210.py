# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtCAT.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2210"


class Esocial2210(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Comunicação de Acidente de Trabalho"""

    _name = "l10n_br_esocial.event.2210"
    _description = "S-2210 Comunicação de Acidente de Trabalho"

    _inherit = ["esocial.2210.esocial2210", "l10n_br_esocial.event.mixin"]

    _esocial2210_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_cat"
    )
    _esocial2210_stacking_mixin = "esocial.2210.esocial2210"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2210_binding_module = "esociallib.esocial.bindings.v_s_01_03_00.evt_cat"

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2210":
            return "S-2210 Comunicação de Acidente de Trabalho"
        return super()._get_spec_view_page_title(spec_prefix)
