# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtFechaEvPer.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1299"


class Esocial1299(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Fechamento dos Eventos Periódicos"""

    _name = "l10n_br_esocial.event.1299"
    _description = "S-1299 Fechamento dos Eventos Periódicos"

    _inherit = ["esocial.1299.esocial1299", "l10n_br_esocial.event.mixin"]

    _esocial1299_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_fecha_ev_per"
    )
    _esocial1299_stacking_mixin = "esocial.1299.esocial1299"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1299_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_fecha_ev_per"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1299":
            return "S-1299 Fechamento dos Eventos Periódicos"
        return super()._get_spec_view_page_title(spec_prefix)
