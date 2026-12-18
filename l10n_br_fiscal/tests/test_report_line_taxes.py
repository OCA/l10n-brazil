# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase


class TestReportLineTaxes(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.brazilian = cls.env["res.partner"].create(
            {"name": "Cliente BR", "country_id": cls.env.ref("base.br").id}
        )
        cls.foreign = cls.env["res.partner"].create(
            {"name": "Customer US", "country_id": cls.env.ref("base.us").id}
        )
        cls.contact = cls.env["res.partner"].create(
            {"name": "Contato", "parent_id": cls.foreign.id}
        )
        cls.no_country = cls.env["res.partner"].create({"name": "Sem pais"})

    def _shows(self, partner):
        return self.company._report_shows_line_taxes(partner)

    def test_all_partners(self):
        self.assertEqual(self.company.report_line_taxes, "all")
        self.assertTrue(self._shows(self.brazilian))
        self.assertTrue(self._shows(self.foreign))

    def test_brazilian_partners(self):
        self.company.report_line_taxes = "brazilian"
        self.assertTrue(self._shows(self.brazilian))
        self.assertTrue(self._shows(self.no_country))
        self.assertFalse(self._shows(self.foreign))
        # a contact follows the country of its company
        self.assertFalse(self._shows(self.contact))

    def test_no_partner(self):
        self.company.report_line_taxes = "none"
        self.assertFalse(self._shows(self.brazilian))
        self.assertFalse(self._shows(self.foreign))

    def test_foreign_company_keeps_the_column(self):
        company = self.env["res.company"].create(
            {"name": "Company US", "country_id": self.env.ref("base.us").id}
        )
        company.report_line_taxes = "none"
        self.assertTrue(company._report_shows_line_taxes(self.brazilian))
