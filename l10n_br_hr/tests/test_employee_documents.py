# Copyright 2026 OCA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.exceptions import AccessError, ValidationError
from odoo.tests import Form, TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestEmployeeDocuments(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.hr_officer = new_test_user(
            cls.env, login="hr_officer_br", groups="base.group_user,hr.group_hr_user"
        )

    def test_formatted_cpf_propagated_on_create(self):
        """The form only has the formatted CPF: given at creation time, it also
        lands on the auto-created work contact."""
        employee = self.env["hr.employee"].create(
            {"name": "Formatted CPF", "vat_formatted_cnpj": "780.048.630-35"}
        )
        self.assertEqual(employee.vat, "78004863035")
        self.assertEqual(employee.work_contact_id.vat, "78004863035")

    def test_invalid_formatted_cpf_on_create(self):
        with self.assertRaises(ValidationError):
            self.env["hr.employee"].create(
                {"name": "Invalid CPF", "vat_formatted_cnpj": "780.048.630-36"}
            )

    def test_documents_typed_in_new_employee_form(self):
        employee_form = Form(self.env["hr.employee"].with_user(self.hr_officer))
        employee_form.name = "New employee"
        employee_form.vat_formatted_cnpj = "780.048.630-35"
        employee_form.l10n_br_rg_code = "12.345.678-9"
        employee = employee_form.save().sudo()
        self.assertEqual(employee.work_contact_id.vat, "78004863035")
        self.assertEqual(employee.work_contact_id.l10n_br_rg_code, "12.345.678-9")

    def test_rg_editable_on_existing_employee(self):
        employee = self.env["hr.employee"].create({"name": "Existing employee"})
        with Form(employee.with_user(self.hr_officer)) as employee_form:
            employee_form.l10n_br_rg_code = "12.345.678-9"
        self.assertEqual(employee.work_contact_id.l10n_br_rg_code, "12.345.678-9")

    def test_documents_kept_on_contact_of_the_user(self):
        """An employee created for a user takes the contact of the user."""
        user = new_test_user(self.env, login="employee_user_br")
        employee = (
            self.env["hr.employee"]
            .with_user(self.hr_officer)
            .create(
                {
                    "name": "Employee user",
                    "user_id": user.id,
                    "vat": "780.048.630-35",
                    "l10n_br_rg_code": "12.345.678-9",
                }
            )
        )
        self.assertEqual(employee.sudo().work_contact_id, user.partner_id)
        self.assertEqual(user.partner_id.vat, "78004863035")
        self.assertEqual(user.partner_id.l10n_br_rg_code, "12.345.678-9")

    def test_cpf_editable_by_hr_officer(self):
        employee = self.env["hr.employee"].create({"name": "Existing employee"})
        with Form(employee.with_user(self.hr_officer)) as employee_form:
            employee_form.vat_formatted_cnpj = "780.048.630-35"
        self.assertEqual(employee.work_contact_id.vat, "78004863035")

    def test_documents_not_editable_without_hr_access(self):
        employee = self.env["hr.employee"].create({"name": "Existing employee"})
        user = new_test_user(self.env, login="plain_user_br")
        with self.assertRaises(AccessError):
            employee.with_user(user).write({"l10n_br_rg_code": "12.345.678-9"})

    def test_hr_officer_can_choose_cbo(self):
        """HR officers manage job positions, so they must read the CBO."""
        cbo = self.env.ref("l10n_br_hr.1")
        found = (
            self.env["l10n_br_hr.cbo"].with_user(self.hr_officer).name_search("010105")
        )
        self.assertIn(cbo.id, [cbo_id for cbo_id, _name in found])
