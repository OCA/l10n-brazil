# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
# Mapped from evtAdmissao.xsd
from odoo import api, fields

from odoo.addons.spec_driven_model.models import spec_models, spec_view

spec_schema = "esocial"
spec_version = "2200"
_employee_fields2200 = {
    "esocial2200_nmTrab": "name",
    "esocial2200_cpfTrab": "vat",
    "esocial2200_dtNascto": "birthday",
    "esocial2200_matricula": "barcode",
}


class Esocial2200(spec_models.StackedModel, spec_view.SpecViewMixin):
    """Cadastramento Inicial do Vínculo e Admissão/Ingresso de Trabalhador"""

    _name = "l10n_br_esocial.event.2200"
    _description = (
        "S-2200 Cadastramento Inicial do Vínculo e Admissão/Ingresso de Trabalhador"
    )

    _inherit = ["esocial.2200.esocial2200", "l10n_br_esocial.event.mixin"]

    _esocial2200_odoo_module = (
        "odoo.addons.l10n_br_esocial_spec.models.v_s_01_03_00.evt_admissao"
    )
    _esocial2200_stacking_mixin = "esocial.2200.esocial2200"
    # where the xsdata binding lives: spec_driven_model imports it to build the
    # binding from the record (export) and to populate the record (import)
    _esocial2200_binding_module = (
        "esociallib.esocial.bindings.v_s_01_03_00.evt_admissao"
    )

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "esocial2200":
            return "S-2200 Cadastramento Inicial do Vínculo e Admissão/Ingresso de…"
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
        for event_field, employee_field in _employee_fields2200.items():
            if not self._fields.get(event_field) or self[event_field]:
                continue
            if employee_field not in employee._fields:
                continue
            if employee[employee_field]:
                self[event_field] = employee[employee_field]
