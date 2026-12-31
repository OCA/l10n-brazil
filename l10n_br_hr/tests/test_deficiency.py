# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import Command
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDeficiency(TransactionCase):
    def test_employee_with_several_deficiencies(self):
        physical = self.env.ref("l10n_br_hr.deficiency_1")
        visual = self.env.ref("l10n_br_hr.deficiency_3")
        with Form(self.env["hr.employee"]) as form:
            form.name = "Several deficiencies"
            form.deficiency_ids.add(physical)
            form.deficiency_ids.add(visual)
        self.assertEqual(form.record.deficiency_ids, physical | visual)

    def test_ambiguous_types_are_archived_but_shown(self):
        """They can't be chosen anymore, but the employees keep them."""
        types = self.env["hr.deficiency"]
        intellectual_mental = self.env.ref("l10n_br_hr.deficiency_4")
        multiple = self.env.ref("l10n_br_hr.deficiency_5")
        self.assertFalse((intellectual_mental | multiple) & types.search([]))
        employee = self.env["hr.employee"].create(
            {
                "name": "Former classification",
                "deficiency_ids": [Command.link(multiple.id)],
            }
        )
        employee.invalidate_recordset()
        self.assertEqual(employee.deficiency_ids, multiple)
