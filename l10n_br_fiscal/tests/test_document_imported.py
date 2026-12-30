# Copyright (C) 2026 - TODAY KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import Command
from odoo.tests import TransactionCase, tagged

from ..constants.fiscal import FISCAL_TAX_ID_FIELDS, TAX_VALUE_FIELDS
from .tools import load_fiscal_fixture_files


@tagged("post_install", "-at_install")
class TestImportedDocumentTaxAmounts(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        load_fiscal_fixture_files(cls.env)
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.product = cls.env.ref("product.product_product_6")
        cls.uom = cls.env.ref("uom.product_uom_unit")
        cls.document_type = cls.env.ref("l10n_br_fiscal.document_55")
        cls.operation = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.operation_line = cls.env.ref("l10n_br_fiscal.fo_compras_compras")
        cls.ipi_tax = cls.env.ref("l10n_br_fiscal.tax_ipi_6_5")
        cls.icms_tax = cls.env.ref("l10n_br_fiscal.tax_icms_18")
        cls.cofins_wh_tax = cls.env.ref("l10n_br_fiscal.tax_cofins_wh_3")
        cls.icmssn_tax = cls.env.ref("l10n_br_fiscal.tax_icms_sn_com_credito")
        cls.cst_icmssn_101 = cls.env.ref("l10n_br_fiscal.cst_icmssn_101")

    def _create_imported_document(self, tax_values, price_unit=210.0):
        line_values = {
            "name": "Imported purchase line",
            "product_id": self.product.id,
            "uom_id": self.uom.id,
            "quantity": 1,
            "price_unit": price_unit,
            "fiscal_operation_type": "in",
            "fiscal_operation_id": self.operation.id,
            "fiscal_operation_line_id": self.operation_line.id,
        }
        line_values.update(tax_values)
        return self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.document_type.id,
                "document_serie": "1",
                "document_number": "4909",
                "issuer": "partner",
                "partner_id": self.partner.id,
                "fiscal_operation_id": self.operation.id,
                "fiscal_operation_type": "in",
                "imported_document": True,
                "fiscal_line_ids": [Command.create(line_values)],
            }
        )

    def test_ipi_from_the_file_reaches_the_document_total(self):
        document = self._create_imported_document(
            {
                "ipi_tax_id": self.ipi_tax.id,
                "ipi_base": 210.0,
                "ipi_percent": 6.5,
                "ipi_value": 13.65,
            }
        )
        line = document.fiscal_line_ids
        self.assertEqual(line.ipi_value, 13.65)
        self.assertEqual(line.amount_tax_not_included, 13.65)
        self.assertEqual(line.amount_tax_included, 0.0)
        self.assertEqual(line.fiscal_amount_tax, 13.65)
        self.assertEqual(document.amount_ipi_value, 13.65)
        self.assertEqual(document.fiscal_amount_tax, 13.65)
        self.assertEqual(
            document.fiscal_amount_total, document.fiscal_amount_untaxed + 13.65
        )

    def test_icms_from_the_file_stays_inside_the_price(self):
        document = self._create_imported_document(
            {
                "icms_tax_id": self.icms_tax.id,
                "icms_base": 210.0,
                "icms_percent": 18.0,
                "icms_value": 37.8,
            }
        )
        line = document.fiscal_line_ids
        self.assertAlmostEqual(line.amount_tax_included, 37.8, places=2)
        self.assertEqual(line.amount_tax_not_included, 0.0)
        self.assertEqual(line.fiscal_amount_tax, 0.0)
        self.assertEqual(document.fiscal_amount_tax, 0.0)
        self.assertEqual(document.fiscal_amount_total, document.fiscal_amount_untaxed)

    def test_icmssn_credit_from_the_file_is_not_an_included_tax(self):
        # Simples Nacional supplier (CSOSN 101): pCredSN/vCredICMSSN is only
        # informative, so the price and the amounts due must stay untouched.
        self.assertTrue(self.icmssn_tax.tax_group_id.tax_include)
        document = self._create_imported_document(
            {
                "icmssn_tax_id": self.icmssn_tax.id,
                "icms_cst_id": self.cst_icmssn_101.id,
                "icmssn_percent": 2.24,
                "icmssn_credit_value": 4.7,
            }
        )
        line = document.fiscal_line_ids
        self.assertEqual(line.icmssn_credit_value, 4.7)
        self.assertEqual(line.amount_tax_included, 0.0)
        self.assertEqual(line.amount_tax_not_included, 0.0)
        self.assertEqual(line.fiscal_amount_tax, 0.0)
        self.assertEqual(document.fiscal_amount_total, document.fiscal_amount_untaxed)
        # Writing a tax field recomputes the amounts and must not bring it back.
        line.write({"icmssn_credit_value": 5.0})
        self.assertEqual(line.amount_tax_included, 0.0)
        self.assertEqual(document.fiscal_amount_total, document.fiscal_amount_untaxed)

    def test_tax_values_from_the_file_are_not_recomputed(self):
        document = self._create_imported_document(
            {
                "ipi_tax_id": self.ipi_tax.id,
                "ipi_base": 210.0,
                "ipi_percent": 9.75,
                "ipi_value": 20.48,
            }
        )
        line = document.fiscal_line_ids
        self.assertEqual(line.ipi_percent, 9.75)
        self.assertEqual(line.ipi_value, 20.48)
        self.assertEqual(line.amount_tax_not_included, 20.48)

    def test_editing_an_imported_tax_value_updates_the_total(self):
        document = self._create_imported_document(
            {
                "ipi_tax_id": self.ipi_tax.id,
                "ipi_base": 210.0,
                "ipi_percent": 6.5,
                "ipi_value": 13.65,
            }
        )
        line = document.fiscal_line_ids
        line.write({"ipi_value": 20.0})
        self.assertEqual(line.amount_tax_not_included, 20.0)
        self.assertEqual(line.fiscal_amount_tax, 20.0)
        self.assertEqual(document.fiscal_amount_tax, 20.0)

    def test_a_withheld_tax_from_the_file_lands_on_its_own_total(self):
        """Withholding does not raise the note total: it is retained from the payment,
        so it belongs to amount_tax_withholding and to neither of the other two."""
        document = self._create_imported_document(
            {
                "cofins_wh_tax_id": self.cofins_wh_tax.id,
                "cofins_wh_base": 210.0,
                "cofins_wh_percent": 3.0,
                "cofins_wh_value": 6.3,
            }
        )
        line = document.fiscal_line_ids
        self.assertEqual(line.amount_tax_withholding, 6.3)
        self.assertEqual(line.amount_tax_included, 0.0)
        self.assertEqual(line.amount_tax_not_included, 0.0)
        self.assertAlmostEqual(
            document.fiscal_amount_total, document.fiscal_amount_untaxed - 6.3, places=2
        )

    def test_ibs_and_cbs_from_the_file_charged_on_top_of_price(self):
        """The file may give the values of the IBS and the CBS without their
        taxes: the tax group of each tax domain tells how they enter the totals."""
        tax_groups = self.env.ref("l10n_br_fiscal.tax_group_ibs") | self.env.ref(
            "l10n_br_fiscal.tax_group_cbs"
        )
        tax_groups.write({"tax_include": False})
        document = self._create_imported_document(
            {
                "ipi_tax_id": self.ipi_tax.id,
                "ipi_value": 13.65,
                "ibs_value": 0.21,
                "cbs_value": 1.89,
            }
        )
        line = document.fiscal_line_ids
        self.assertFalse(line.ibs_tax_id)
        self.assertFalse(line.cbs_tax_id)
        self.assertAlmostEqual(line.amount_tax_not_included, 15.75, places=2)
        self.assertAlmostEqual(line.amount_rtc_not_included, 2.1, places=2)
        self.assertAlmostEqual(
            document.fiscal_total_without_rtc,
            document.fiscal_amount_untaxed + 13.65,
            places=2,
        )

    def test_every_line_tax_field_has_a_value_field(self):
        line_fields = self.env["l10n_br_fiscal.document.line"]._fields
        for tax_field in FISCAL_TAX_ID_FIELDS:
            tax_domain = tax_field[: -len("_tax_id")]
            self.assertIn(tax_domain, TAX_VALUE_FIELDS)
            self.assertIn(TAX_VALUE_FIELDS[tax_domain], line_fields)

    def test_recomputing_keeps_the_taxes_of_the_file(self):
        document = self._create_imported_document(
            {
                "ipi_tax_id": self.ipi_tax.id,
                "ipi_base": 210.0,
                "ipi_percent": 6.5,
                "ipi_value": 13.65,
                "icms_tax_id": self.icms_tax.id,
                "icms_base": 210.0,
                "icms_percent": 18.0,
                "icms_value": 37.8,
            }
        )
        line = document.fiscal_line_ids
        self.assertEqual(line.fiscal_tax_ids, self.ipi_tax | self.icms_tax)

        line._compute_fiscal_tax_ids()

        self.assertEqual(line.fiscal_tax_ids, self.ipi_tax | self.icms_tax)

    def test_imported_tax_values_come_from_the_file(self):
        document = self._create_imported_document(
            {
                "ipi_tax_id": self.ipi_tax.id,
                "ipi_base": 210.0,
                "ipi_percent": 6.5,
                "ipi_value": 13.65,
                "icms_tax_id": self.icms_tax.id,
                "icms_base": 210.0,
                "icms_percent": 18.0,
                "icms_value": 37.8,
            }
        )
        imported_values = document.fiscal_line_ids._get_imported_tax_values()

        self.assertEqual(sorted(imported_values), ["icms", "ipi"])
        self.assertEqual(imported_values["ipi"]["tax_value"], 13.65)
        self.assertFalse(imported_values["ipi"]["tax_include"])
        self.assertEqual(imported_values["icms"]["tax_value"], 37.8)
        self.assertTrue(imported_values["icms"]["tax_include"])

    def test_a_line_that_was_not_imported_has_no_imported_tax_values(self):
        document = self._create_imported_document({})
        document.imported_document = False

        self.assertIsNone(document.fiscal_line_ids._get_imported_tax_values())

    def test_imported_value_without_tax_gets_the_group_of_its_domain(self):
        document = self._create_imported_document(
            {"ipi_base": 210.0, "ipi_value": 13.65}
        )
        line = document.fiscal_line_ids
        self.assertFalse(line.ipi_tax_id)

        imported_values = line._get_imported_tax_values()

        self.assertEqual(imported_values["ipi"]["tax_value"], 13.65)
        self.assertFalse(imported_values["ipi"]["tax_include"])
        self.assertFalse(imported_values["ipi"]["tax_withholding"])
        self.assertEqual(line.amount_tax_not_included, 13.65)

    def test_recompute_keeps_explicit_taxes_without_tax_fields(self):
        document = self._create_imported_document({})
        line = document.fiscal_line_ids
        line.write(
            {"fiscal_tax_ids": [Command.set((self.ipi_tax | self.icms_tax).ids)]}
        )

        line._compute_fiscal_tax_ids()

        self.assertEqual(line.fiscal_tax_ids, self.ipi_tax | self.icms_tax)

    def test_an_imported_line_without_operation_line_keeps_the_taxes_of_the_file(
        self,
    ):
        document = self._create_imported_document(
            {
                "fiscal_operation_line_id": False,
                "ipi_tax_id": self.ipi_tax.id,
                "ipi_base": 210.0,
                "ipi_percent": 6.5,
                "ipi_value": 13.65,
                "icms_tax_id": self.icms_tax.id,
                "icms_base": 210.0,
                "icms_percent": 18.0,
                "icms_value": 37.8,
            }
        )
        line = document.fiscal_line_ids
        self.assertFalse(line.fiscal_operation_line_id)
        self.assertEqual(line.fiscal_tax_ids, self.ipi_tax | self.icms_tax)

    def test_a_withholding_added_manually_is_computed_by_the_engine(self):
        """A withholding the file does not declare keeps being computed."""
        document = self._create_imported_document({}, price_unit=1000.0)
        line = document.fiscal_line_ids
        self.assertNotIn("pis_wh", line._get_imported_tax_values())
        pis_wh_tax = self.env.ref("l10n_br_fiscal.tax_pis_wh_0_65")

        line.write({"pis_wh_tax_id": pis_wh_tax.id})

        self.assertEqual(line.amount_tax_withholding, 6.5)
        self.assertAlmostEqual(document.fiscal_amount_total, 993.5, places=2)
        self.assertEqual(line._get_missing_imported_withholding_taxes(), pis_wh_tax)
        self.assertNotIn("pis_wh", line._get_imported_tax_values())
        # The value follows the line price instead of being frozen as if it
        # came from the file.
        line.write({"price_unit": 2000.0})
        self.assertEqual(line.amount_tax_withholding, 13.0)

    def _add_pis_wh_through_fiscal_taxes(self, document):
        line = document.fiscal_line_ids
        pis_wh_tax = self.env.ref("l10n_br_fiscal.tax_pis_wh_0_65")
        line.write({"fiscal_tax_ids": [Command.set(pis_wh_tax.ids)]})
        self.assertEqual(line.pis_wh_tax_id, pis_wh_tax)
        self.assertEqual(line.fiscal_tax_ids, pis_wh_tax)
        self.assertEqual(line.amount_tax_withholding, 6.5)
        return line

    def test_a_withholding_removed_from_fiscal_taxes_stays_removed(self):
        """Removing a manual withholding also clears its mirrored tax field."""
        document = self._create_imported_document({}, price_unit=1000.0)
        line = self._add_pis_wh_through_fiscal_taxes(document)

        line.write({"fiscal_tax_ids": [Command.set([])]})

        self.assertFalse(line.pis_wh_tax_id)
        self.assertFalse(line.fiscal_tax_ids)
        self.assertEqual(line.amount_tax_withholding, 0.0)
        self.assertAlmostEqual(document.fiscal_amount_total, 1000.0, places=2)
        # A later recompute must not bring the withholding back.
        line._compute_fiscal_tax_ids()
        line.write({"price_unit": 2000.0})
        self.assertFalse(line.pis_wh_tax_id)
        self.assertFalse(line.fiscal_tax_ids)
        self.assertEqual(line.amount_tax_withholding, 0.0)
        self.assertAlmostEqual(document.fiscal_amount_total, 2000.0, places=2)

    def test_a_withholding_removed_while_changing_operation_stays_removed(self):
        document = self._create_imported_document({}, price_unit=1000.0)
        line = self._add_pis_wh_through_fiscal_taxes(document)
        other_line = self.env.ref("l10n_br_fiscal.fo_compras_compras_uso_consumo")

        line.write(
            {
                "fiscal_tax_ids": [Command.set([])],
                "fiscal_operation_line_id": other_line.id,
            }
        )

        self.assertEqual(line.fiscal_operation_line_id, other_line)
        self.assertFalse(line.pis_wh_tax_id)
        self.assertFalse(line.fiscal_tax_ids)
        self.assertEqual(line.amount_tax_withholding, 0.0)
        self.assertAlmostEqual(document.fiscal_amount_total, 1000.0, places=2)

    def test_a_withheld_tax_from_the_file_is_not_recomputed(self):
        """The withholding declared by the file stays authoritative."""
        document = self._create_imported_document(
            {
                "cofins_wh_tax_id": self.cofins_wh_tax.id,
                "cofins_wh_base": 210.0,
                "cofins_wh_percent": 3.0,
                "cofins_wh_value": 9.99,
            }
        )
        line = document.fiscal_line_ids

        self.assertEqual(line.amount_tax_withholding, 9.99)
        self.assertEqual(
            line._get_imported_tax_values()["cofins_wh"]["tax_value"], 9.99
        )
        self.assertEqual(
            line._get_missing_imported_withholding_taxes(),
            self.env["l10n_br_fiscal.tax"],
        )
