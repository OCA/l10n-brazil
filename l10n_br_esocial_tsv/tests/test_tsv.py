# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The TSVE family: the worker has no hr.employee behind it."""

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestTsv(TransactionCase):
    def test_the_family_is_tsv(self):
        for code in ("2300", "2306", "2399"):
            event = self.env[f"l10n_br_esocial.event.{code}"].create(
                {"company_id": self.env.company.id}
            )
            self.assertEqual(event._esocial_family(), "tsv", code)

    def test_there_is_no_employee_to_prefill_from(self):
        # a sócio or an autônomo is not an hr.employee, so the generated model
        # carries no employee_id: the payload is the only source
        for code in ("2300", "2306", "2399"):
            model = self.env[f"l10n_br_esocial.event.{code}"]
            self.assertNotIn("employee_id", model._fields, code)
