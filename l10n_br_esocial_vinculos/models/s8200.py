# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtAnotJud.xsd

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "8200"


class Esocial8200(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Anotação Judicial do Vínculo"""

    _name = "l10n_br_esocial.event.8200"
    _description = "S-8200 Anotação Judicial do Vínculo"

    _inherit = ["esocial.8200.esocial8200", "l10n_br_esocial.event.mixin"]

    _esocial8200_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_anot_jud"
    )
    _esocial8200_stacking_mixin = "esocial.8200.esocial8200"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial8200_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_anot_jud"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial8200":
            return "S-8200 Anotação Judicial do Vínculo"
        return super()._get_spec_view_page_title(spec_prefix)
