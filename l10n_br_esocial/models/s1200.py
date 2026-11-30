# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtRemun.xsd
from odoo import api, fields

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "1200"
_employee_fields1200 = {
    "esocial1200_cpfTrab": "vat",
    "esocial1200_matricula": "barcode",
}


class Esocial1200(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Remuneração de Trabalhador vinculado ao Regime Geral de Previd. Social"""

    _name = "l10n_br_esocial.event.1200"
    _description = (
        "S-1200 Remuneração de Trabalhador vinculado ao Regime Geral de Previd. Social"
    )

    _inherit = ["esocial.1200.esocial1200", "l10n_br_esocial.event.mixin"]

    _esocial1200_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_remun"
    )
    _esocial1200_stacking_mixin = "esocial.1200.esocial1200"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial1200_binding_module = "esociallib.esocial.bindings.v_s_01_03_00.evt_remun"

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial1200":
            return "S-1200 Remuneração de Trabalhador vinculado ao Regime Geral de…"
        return super()._get_spec_view_page_title(spec_prefix)

    employee_id = fields.Many2one(
        "hr.employee", string="Funcionário", index=True, ondelete="restrict"
    )

    @api.onchange("employee_id")
    def _onchange_employee_id(self):
        """Prefill the worker identification from the employee.

        Only what is still empty: the event keeps the values it was filled with,
        and the fields stay editable for a declaration about someone who is not
        (or no longer) an employee record.
        """
        if not self.employee_id:
            return
        employee = self.employee_id
        for event_field, employee_field in _employee_fields1200.items():
            if not self._fields.get(event_field) or self[event_field]:
                continue
            if employee_field not in employee._fields:
                continue
            if employee[employee_field]:
                self[event_field] = employee[employee_field]
