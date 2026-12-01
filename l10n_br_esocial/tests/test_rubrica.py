# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from psycopg2 import IntegrityError

from odoo.tests import TransactionCase
from odoo.tools import mute_logger


class TestRubrica(TransactionCase):
    """The S-1010 catalogue, shaped to be mapped onto hr.salary.rule later."""

    def _values(self, **kwargs):
        values = {
            "code": "0010",
            "name": "Salário base",
            "ide_tab_rubr": "1",
            "nat_rubr": "1000",
            "tp_rubr": "1",
        }
        values.update(kwargs)
        return values

    def test_create_rubrica(self):
        rubrica = self.env["l10n_br_esocial.rubrica"].create(self._values())
        self.assertEqual(rubrica.code, "0010")
        self.assertEqual(rubrica.tp_rubr, "1")

    def test_code_is_unique_per_company(self):
        self.env["l10n_br_esocial.rubrica"].create(self._values())
        with mute_logger("odoo.sql_db"), self.assertRaises(IntegrityError):
            self.env["l10n_br_esocial.rubrica"].create(self._values(name="Outra"))

    def test_payroll_compatible_natural_key(self):
        """The glue with OCA/payroll maps rubrica.code <-> hr.salary.rule.code."""
        rubrica = self.env["l10n_br_esocial.rubrica"].create(self._values())
        for name in ("code", "name", "active", "company_id"):
            self.assertIn(name, rubrica._fields)
