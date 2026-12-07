# Copyright 2026 Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import date, datetime

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPisCofinsSunsetWarning(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pis_cofins = cls.env.ref("l10n_br_fiscal.tax_pis_outros") | cls.env.ref(
            "l10n_br_fiscal.tax_cofins_outros"
        )
        cls.tax_issqn = cls.env.ref("l10n_br_fiscal.tax_issqn_5")

    def _line(self, taxes, document_date=None):
        vals = {"fiscal_tax_ids": [(6, 0, taxes.ids)]}
        if document_date:
            vals["document_id"] = (
                self.env["l10n_br_fiscal.document"]
                .new({"document_date": document_date})
                .id
            )
        return self.env["l10n_br_fiscal.document.line"].new(vals)

    def test_before_sunset(self):
        line = self._line(self.pis_cofins, date(2026, 12, 31))
        self.assertFalse(line._has_pis_cofins_after_sunset())

    def test_on_sunset_date_in_company_timezone(self):
        # document_date is stored in UTC: 03:00 UTC is midnight in Brasília
        line = self._line(self.pis_cofins, datetime(2027, 1, 1, 3, 0))
        self.assertTrue(line._has_pis_cofins_after_sunset())
        line = self._line(self.pis_cofins, datetime(2027, 1, 1, 2, 59))
        self.assertFalse(line._has_pis_cofins_after_sunset())

    def test_after_sunset(self):
        line = self._line(self.pis_cofins, date(2027, 6, 1))
        self.assertTrue(line._has_pis_cofins_after_sunset())

    def test_without_pis_cofins(self):
        line = self._line(self.tax_issqn, date(2027, 6, 1))
        self.assertFalse(line._has_pis_cofins_after_sunset())

    def test_without_date(self):
        line = self._line(self.pis_cofins)
        self.assertFalse(line._has_pis_cofins_after_sunset())

    def test_explicit_reference_date(self):
        line = self._line(self.pis_cofins, date(2020, 1, 1))
        self.assertTrue(line._has_pis_cofins_after_sunset(date(2027, 6, 1)))
