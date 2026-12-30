# Copyright 2026 OCA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import importlib.util

from odoo.tests import TransactionCase, tagged
from odoo.tools import file_path


@tagged("post_install", "-at_install")
class TestEmployeeActions(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.native_action = cls.env.ref("hr.open_view_employee_list_my")

    def test_native_action_lists_every_employee(self):
        """Other modules open the native action, so it can't be filtered."""
        self.assertNotIn("employee_relationship_type", self.native_action.domain)
        self.assertNotIn("employee_relationship_type", self.native_action.context)

    def test_own_action_lists_regular_employees(self):
        action = self.env.ref("l10n_br_hr.hr_employee_funcionario_action")
        self.assertIn("employee_relationship_type", action.domain)
        self.assertEqual(
            self.env.ref("l10n_br_hr.hr_menu_employee_funcionario").action, action
        )

    def test_migration_restores_native_action(self):
        self.native_action.write(
            {
                "domain": "[('employee_relationship_type','=', 'funcionario')]",
                "context": "{'default_employee_relationship_type': 'funcionario'}",
            }
        )
        menu = self.env["ir.ui.menu"].create({"name": "Legacy menu"})
        self.env["ir.model.data"].create(
            {
                "module": "hr",
                "name": "menu_open_view_employee_list_my",
                "model": "ir.ui.menu",
                "res_id": menu.id,
            }
        )
        path = file_path("l10n_br_hr/migrations/18.0.1.10.2/pre-migrate.py")
        spec = importlib.util.spec_from_file_location("action_pre_migrate", path)
        migration = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(migration)
        migration.migrate(self.env.cr, "18.0.1.10.1")
        self.env.invalidate_all()
        self.assertEqual(
            self.native_action.domain, "[('company_id', 'in', allowed_company_ids)]"
        )
        self.assertEqual(self.native_action.context, "{'chat_icon': True}")
        self.assertFalse(menu.exists())
        # a filter that didn't come from this module is kept
        self.native_action.write({"domain": "[('active', '=', True)]"})
        migration.migrate(self.env.cr, "18.0.1.10.1")
        self.assertEqual(self.native_action.domain, "[('active', '=', True)]")
