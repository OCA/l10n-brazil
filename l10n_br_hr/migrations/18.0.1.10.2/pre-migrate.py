# Copyright 2026 OCA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """This module used to filter the employees action of hr and to create a menu
    under the hr namespace: restore the former and remove the latter."""
    env = api.Environment(cr, SUPERUSER_ID, {})
    action = env.ref("hr.open_view_employee_list_my", raise_if_not_found=False)
    if action:
        if "employee_relationship_type" in (action.domain or ""):
            action.domain = "[('company_id', 'in', allowed_company_ids)]"
        if "employee_relationship_type" in (action.context or ""):
            action.context = "{'chat_icon': True}"
    menu = env.ref("hr.menu_open_view_employee_list_my", raise_if_not_found=False)
    if menu:
        menu.unlink()
