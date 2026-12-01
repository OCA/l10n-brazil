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
    "esocial2200_sexo": "gender",
    "esocial2200_estCiv": "marital",
    "esocial2200_racaCor": "ethnicity.code",
    "esocial2200_grauInstr": "education_level_id.code",
}
_contract_fields2200 = {
    "esocial2200_dtAdm": "date_start",
    "esocial2200_tpAdmissao": "admission_type_id.code",
    "esocial2200_nmCargo": "job_id.name",
    "esocial2200_CBOCargo": "job_id.cbo_id.code",
    "esocial2200_matricula": "employee_id.barcode",
    "esocial2200_nrInsc": "company_id.vat",
    "esocial2200_tpInsc": "company_id.esocial_tp_insc",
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
        (or no longer) an employee record. The enum and code conversions live in
        the mixin, next to the other leiaute rules.
        """
        self._esocial_fill_from(self.employee_id, _employee_fields2200)

    contract_id = fields.Many2one(
        "hr.contract", string="Contrato", index=True, ondelete="restrict"
    )

    @api.onchange("contract_id")
    def _onchange_contract_id(self):
        """Prefill the admission from the contract and the establishment."""
        if not self.contract_id:
            return
        if not self.employee_id:
            self.employee_id = self.contract_id.employee_id
        self._esocial_fill_from(self.contract_id, _contract_fields2200)
