# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import date, datetime, timedelta

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged

from .tools import load_fiscal_fixture_files


@tagged("post_install", "-at_install")
class TestPisCofinsValidity(TransactionCase):
    """``_build_mapping_result_piscofins`` must only consider a
    ``l10n_br_fiscal.tax.pis.cofins`` ("CT" - código de tributação) record
    valid on ``reference_date``, using the ``date_start``/``date_end``
    fields it already inherits from ``l10n_br_fiscal.data.abstract`` (the
    same fields/data already used e.g. for the LC 214/2025 PIS/COFINS
    sunset, as in ``tax_piscofins_4313_227``), instead of always applying
    it regardless of the document date.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_fiscal_fixture_files(cls.env)
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.tax_pis_outros = cls.env.ref("l10n_br_fiscal.tax_pis_outros")
        cls.tax_cofins_outros = cls.env.ref("l10n_br_fiscal.tax_cofins_outros")
        cls.ncm = cls.env["l10n_br_fiscal.ncm"].create(
            {
                "code": "99999999",
                "name": "Test NCM for PIS/COFINS validity",
            }
        )

    def _create_piscofins(self, **date_values):
        ct = self.env["l10n_br_fiscal.tax.pis.cofins"].create(
            {
                "code": "test-validity",
                "name": "Test PIS/COFINS validity",
                "piscofins_type": "ncm",
                "tax_pis_id": self.tax_pis_outros.id,
                "tax_cofins_id": self.tax_cofins_outros.id,
                **date_values,
            }
        )
        self.ncm.piscofins_ids = [Command.link(ct.id)]
        return ct

    def _map_piscofins(self, reference_date=None):
        mapping_result = {"taxes": {}}
        operation_line = self.env["l10n_br_fiscal.operation.line"].new({})
        operation_line._build_mapping_result_piscofins(
            mapping_result, self.company, self.ncm, reference_date=reference_date
        )
        return mapping_result["taxes"]

    def test_piscofins_applies_when_no_dates_set(self):
        self._create_piscofins()
        taxes = self._map_piscofins()
        self.assertEqual(taxes.get(self.tax_pis_outros.tax_domain), self.tax_pis_outros)

    def test_piscofins_excluded_after_date_end(self):
        # the expired NCM setup is ignored and the company regime applies.
        # days=2 keeps this clear of fiscal_reference_date's UTC->Brasília
        # shift (reference_date can land a calendar day behind "now" in UTC).
        self._create_piscofins(date_end=date.today() - timedelta(days=2))
        taxes = self._map_piscofins()
        self.assertEqual(
            taxes.get(self.tax_pis_outros.tax_domain),
            self.company.piscofins_id.tax_pis_id,
        )

    def test_piscofins_applies_before_date_end(self):
        self._create_piscofins(date_end=date.today() + timedelta(days=1))
        taxes = self._map_piscofins()
        self.assertEqual(taxes.get(self.tax_pis_outros.tax_domain), self.tax_pis_outros)

    def test_piscofins_excluded_when_company_regime_also_expired(self):
        # neither the NCM setup nor the company regime is valid: no
        # PIS/COFINS tax is applied at all. days=2, see the comment above.
        self._create_piscofins(date_end=date.today() - timedelta(days=2))
        self.company.piscofins_id.date_end = date.today() - timedelta(days=2)
        taxes = self._map_piscofins()
        self.assertNotIn(self.tax_pis_outros.tax_domain, taxes)
        self.assertNotIn(self.tax_cofins_outros.tax_domain, taxes)

    def test_piscofins_respects_explicit_reference_date(self):
        self._create_piscofins(date_end=date(2026, 12, 31))
        taxes = self._map_piscofins(
            reference_date=fields.Datetime.to_datetime("2027-02-04")
        )
        self.assertNotEqual(
            taxes.get(self.tax_pis_outros.tax_domain), self.tax_pis_outros
        )


@tagged("post_install", "-at_install")
class TestPisCofinsSunset(TransactionCase):
    """``_has_pis_cofins_after_sunset`` must flag a line carrying PIS/COFINS
    on or after the tax reform sunset date, regardless of how the taxes got
    on the line (automatic mapping or manual selection)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.pis_cofins = cls.env.ref("l10n_br_fiscal.tax_pis_outros") | cls.env.ref(
            "l10n_br_fiscal.tax_cofins_outros"
        )
        cls.tax_issqn = cls.env.ref("l10n_br_fiscal.tax_issqn_5")

    def _line(self, taxes, document_date=None):
        vals = {"fiscal_tax_ids": [Command.set(taxes.ids)]}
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
        line = self._line(self.pis_cofins, datetime(2027, 3, 1, 3, 0))
        self.assertTrue(line._has_pis_cofins_after_sunset())
        line = self._line(self.pis_cofins, datetime(2027, 3, 1, 2, 59))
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

    def test_sunset_date_overridden_by_system_parameter(self):
        # a later sunset date postpones the block
        self.env["ir.config_parameter"].sudo().set_param(
            "l10n_br_fiscal.pis_cofins_sunset_date", "2028-01-01"
        )
        line = self._line(self.pis_cofins, date(2027, 6, 1))
        self.assertFalse(line._has_pis_cofins_after_sunset())
        # a plain date becomes midnight UTC, which is still the previous day
        # in Brasília: use noon so the comparison lands on 2028-01-01 there
        line = self._line(self.pis_cofins, datetime(2028, 1, 1, 12, 0))
        self.assertTrue(line._has_pis_cofins_after_sunset())

    def test_sunset_date_overridden_earlier_by_system_parameter(self):
        # an earlier sunset date anticipates the block
        self.env["ir.config_parameter"].sudo().set_param(
            "l10n_br_fiscal.pis_cofins_sunset_date", "2026-06-01"
        )
        line = self._line(self.pis_cofins, date(2026, 7, 1))
        self.assertTrue(line._has_pis_cofins_after_sunset())
