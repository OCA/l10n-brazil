# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import base64
from pathlib import Path

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestImportExtra(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(
            context=dict(
                cls.env.context,
                tracking_disable=True,
                disable_cpf_cnpj_validation=True,
            )
        )
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.operation = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.uom = cls.env.ref("uom.product_uom_unit")
        cls.issuer_nf3e = cls._create_issuer(
            "42124473000199", "Distribuidora Lumina de Energia S.A."
        )
        cls.issuer_nfag = cls._create_issuer(
            "59594315000157", "Saneamento Exemplo S.A."
        )
        cls.issuer_nfcom = cls._create_issuer(
            "06117473000150", "Unimake Solucoes Corporativas"
        )
        cls.product_energy = cls._create_product("CONSUMO", "Energia")
        cls.product_water = cls._create_product("AGUA", "Água")
        cls.product_telco = cls._create_product("1", "Telecom")

    @classmethod
    def _create_issuer(cls, vat, name):
        partner = cls.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", vat)], limit=1
        )
        if partner:
            return partner
        return cls.env["res.partner"].create(
            {
                "name": name,
                "legal_name": name,
                "vat": vat,
                "is_company": True,
            }
        )

    @classmethod
    def _create_product(cls, code, name):
        product = cls.env["product.product"].search(
            [("default_code", "=", code)], limit=1
        )
        if product:
            return product
        return cls.env["product.product"].create(
            {
                "name": name,
                "default_code": code,
                "purchase_ok": True,
                "uom_id": cls.uom.id,
                "uom_po_id": cls.uom.id,
            }
        )

    def _import_fixture(self, name, replacements=(), company=None):
        xml_bytes = (Path(__file__).parent / "fixtures" / f"{name}.xml").read_bytes()
        for old, new in replacements:
            self.assertIn(old, xml_bytes)
            xml_bytes = xml_bytes.replace(old, new)
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": (company or self.company).id,
                "file": base64.b64encode(xml_bytes),
                "file_name": f"{name}.xml",
            }
        )
        wizard._onchange_file()
        if name in ("nfag", "nfgas"):
            # These layouts have no CFOP from which to infer the operation.
            self.assertFalse(wizard.fiscal_operation_id)
        if not wizard.fiscal_operation_id:
            wizard.fiscal_operation_id = self.operation
        binding, edoc = wizard._import_edoc()
        return wizard, binding, edoc

    def _assert_common_document(self, wizard, edoc, model, key, number, serie):
        self.assertEqual(edoc.document_type_id.code, model)
        self.assertTrue(edoc.imported_document)
        self.assertEqual(edoc.issuer, "partner")
        self.assertEqual(edoc.state_edoc, "em_digitacao")
        self.assertEqual(edoc.document_key, key)
        self.assertEqual(len(edoc.document_key), 44)
        self.assertEqual(edoc.document_number, number)
        self.assertEqual(edoc.document_serie, serie)
        self.assertEqual(edoc.company_id, self.company)
        self.assertEqual(
            wizard.amount_total,
            {"62": 111.54, "66": 23.0, "75": 60.0, "76": 100.0}[model],
        )
        self.assertGreater(edoc.fiscal_amount_total, 0.0)
        self.assertTrue(
            self.env["ir.attachment"].search(
                [("res_model", "=", edoc._name), ("res_id", "=", edoc.id)]
            )
        )

    def test_import_nf3e(self):
        wizard, binding, edoc = self._import_fixture("nf3e")
        self.assertEqual(type(binding).__name__, "Nf3E")
        self._assert_common_document(
            wizard,
            edoc,
            "66",
            "41241142124473000199661230000000011098765432",
            "1",
            "123",
        )
        self.assertEqual(edoc.partner_id, self.issuer_nf3e)
        self.assertEqual(
            edoc.document_date, fields.Datetime.to_datetime("2025-03-17 18:48:20")
        )
        self.assertEqual(edoc.consumption_class_code, "02")
        self.assertEqual(edoc.connection_type, "1")
        self.assertEqual(edoc.tension_group_code, "01")
        self.assertEqual(edoc.utility_contract, "1")
        self.assertEqual(edoc.billing_competence, "202503")
        self.assertEqual(edoc.billing_due_date, fields.Date.to_date("2025-03-17"))
        self.assertEqual(edoc.fiscal_operation_id, self.operation)

        self.assertEqual(len(edoc.fiscal_line_ids), 1)
        line = edoc.fiscal_line_ids
        self.assertEqual(line.name, "produto teste")
        self.assertEqual(line.product_id, self.product_energy)
        self.assertEqual(line.uom_id, self.uom)
        self.assertAlmostEqual(line.quantity, 2345.333, places=2)
        self.assertAlmostEqual(line.price_unit, 123.45)
        self.assertEqual(line.classification_code, "4109401")
        self.assertEqual(line.cfop_id.code, "2101")
        self.assertEqual(line.icms_cst_id.code, "00")
        self.assertAlmostEqual(line.icms_base, 123.0)
        self.assertAlmostEqual(line.icms_percent, 12.13)
        self.assertAlmostEqual(line.icms_value, 23.33)
        self.assertAlmostEqual(line.icmsfcp_value, 33.40)
        self.assertAlmostEqual(line.pis_value, 4.44)
        self.assertAlmostEqual(line.cofins_value, 33.0)
        # the matched fiscal tax records (traceability, like the NFe import):
        # ICMS falls back to the NT tax; the fixture's PIS/COFINS rates (3%,
        # 5.55%) have no matching demo tax, so those stay empty (same as the
        # NFe import, which does not create PIS/COFINS taxes either).
        self.assertEqual(
            line.icms_tax_id.tax_group_id,
            self.env.ref("l10n_br_fiscal.tax_group_icms"),
        )
        self.assertIn(line.icms_tax_id, line.fiscal_tax_ids)
        self.assertFalse(line.pis_tax_id)
        self.assertFalse(line.cofins_tax_id)
        self.assertAlmostEqual(
            edoc.fiscal_amount_total,
            sum(edoc.fiscal_line_ids.mapped("fiscal_amount_total")),
        )

    def test_import_nfag(self):
        wizard, binding, edoc = self._import_fixture("nfag")
        self.assertEqual(type(binding).__name__, "Nfag")
        self._assert_common_document(
            wizard,
            edoc,
            "75",
            "35261159594315000157750010000001231045678910",
            "123",
            "1",
        )
        self.assertEqual(edoc.partner_id, self.issuer_nfag)
        self.assertEqual(
            edoc.document_date, fields.Datetime.to_datetime("2026-11-20 13:15:00")
        )
        self.assertEqual(edoc.fiscal_operation_id, self.operation)
        self.assertEqual(len(edoc.fiscal_line_ids), 1)
        line = edoc.fiscal_line_ids
        self.assertEqual(line.name, "Fornecimento de agua")
        self.assertEqual(line.product_id, self.product_water)
        self.assertEqual(line.uom_id, self.uom)
        self.assertEqual(line.quantity, 15.0)
        self.assertEqual(line.price_unit, 4.0)
        self.assertEqual(line.classification_code, "0100101")
        # Declared IBS/CBS values (gIBSCBS group) must be kept.
        self.assertEqual(line.ibs_cst_id.code, "000")
        self.assertEqual(line.cbs_cst_id.code, "000")
        self.assertEqual(line.tax_classification_id.code, "000001")
        self.assertAlmostEqual(line.ibs_base, 60.0)
        self.assertAlmostEqual(line.ibs_percent, 0.1)
        self.assertAlmostEqual(line.ibs_value, 0.06)
        self.assertAlmostEqual(line.cbs_base, 60.0)
        self.assertAlmostEqual(line.cbs_percent, 0.9)
        self.assertAlmostEqual(line.cbs_value, 0.54)
        self.assertEqual(line.ibs_tax_id, self.env.ref("l10n_br_fiscal.tax_ibs_0_1"))
        self.assertEqual(line.cbs_tax_id, self.env.ref("l10n_br_fiscal.tax_cbs_0_9"))

    def test_import_nfgas(self):
        wizard, binding, edoc = self._import_fixture("nfgas")
        self.assertEqual(type(binding).__name__, "Nfgas")
        self._assert_common_document(
            wizard,
            edoc,
            "76",
            "35261159594315000157760010000001231045678913",
            "123",
            "1",
        )
        self.assertEqual(edoc.partner_id, self.issuer_nfag)
        self.assertEqual(
            edoc.document_date, fields.Datetime.to_datetime("2026-11-20 13:15:00")
        )
        self.assertEqual(edoc.fiscal_operation_id, self.operation)
        self.assertEqual(len(edoc.fiscal_line_ids), 1)
        line = edoc.fiscal_line_ids
        self.assertEqual(line.name, "Consumo do mes")
        self.assertEqual(line.product_id, self.product_energy)
        self.assertEqual(line.quantity, 20.0)
        self.assertEqual(line.price_unit, 5.0)
        self.assertEqual(line.classification_code, "0100101")
        self.assertEqual(line.icms_cst_id.code, "00")
        self.assertEqual(line.icms_base, 100.0)
        self.assertEqual(line.icms_percent, 12.0)
        self.assertEqual(line.icms_value, 12.0)
        self.assertEqual(
            line.icms_tax_id.tax_group_id,
            self.env.ref("l10n_br_fiscal.tax_group_icms"),
        )
        # The fixture declares the IBSCBS group without amounts.
        self.assertEqual(line.ibs_cst_id.code, "000")
        self.assertEqual(line.cbs_cst_id.code, "000")
        self.assertEqual(line.tax_classification_id.code, "000001")

    def test_import_nfcom(self):
        wizard, binding, edoc = self._import_fixture("nfcom")
        self.assertEqual(type(binding).__name__, "Nfcom")
        self._assert_common_document(
            wizard,
            edoc,
            "62",
            "41250306117473000150620010000001231012345675",
            "123",
            "1",
        )
        self.assertEqual(edoc.partner_id, self.issuer_nfcom)
        self.assertEqual(edoc.utility_contract, "123")
        self.assertEqual(edoc.fiscal_operation_id, self.operation)
        self.assertEqual(
            edoc.document_date, fields.Datetime.to_datetime("2025-03-06 12:48:58")
        )
        self.assertEqual(len(edoc.fiscal_line_ids), 1)
        line = edoc.fiscal_line_ids
        self.assertEqual(line.name, "teste")
        self.assertEqual(line.product_id, self.product_telco)
        self.assertEqual(line.quantity, 1.12)
        self.assertAlmostEqual(line.price_unit, 1.123, places=2)
        self.assertEqual(line.classification_code, "1234567")
        self.assertEqual(line.cfop_id.code, "2101")
        self.assertEqual(line.icms_cst_id.code, "00")
        self.assertEqual(line.icms_base, 1.11)
        self.assertEqual(line.icms_percent, 1.15)
        self.assertEqual(line.icms_value, 1.17)
        self.assertEqual(line.pis_cst_id.code, "09")
        self.assertEqual(line.pis_value, 1587.45)
        self.assertEqual(line.cofins_cst_id.code, "01")
        self.assertEqual(line.cofins_value, 11.98)

    def test_reimport_is_idempotent(self):
        for name in ("nf3e", "nfag", "nfgas", "nfcom"):
            _wizard, _binding, edoc = self._import_fixture(name)
            _wizard, _binding, edoc_again = self._import_fixture(name)
            self.assertEqual(edoc_again, edoc)

    def _skip_without_purchase_journal(self):
        journal = self.env["account.journal"].search(
            [
                ("type", "=", "purchase"),
                ("company_id", "=", self.company.id),
            ],
            limit=1,
        )
        if not journal:
            self.skipTest("No purchase journal configured for the test company")

    def test_import_vendor_bill_when_account_is_installed(self):
        account_move = self.env.get("account.move")
        if account_move is None or not hasattr(account_move, "import_fiscal_document"):
            self.skipTest("l10n_br_account is not installed")
        self._skip_without_purchase_journal()
        _wizard, _binding, edoc = self._import_fixture("nf3e")
        move_form = account_move.import_fiscal_document(edoc, move_type="in_invoice")
        move = account_move.browse(move_form.id)
        self.assertTrue(move.exists())
        self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(move.fiscal_document_id, edoc)
        self.assertEqual(len(move.invoice_line_ids), 1)
        self.assertEqual(move.invoice_line_ids.product_id, self.product_energy)

    def test_import_nfcom_line_adjustments(self):
        """vDesc/vOutro must reach the line (2 x 100 - 30 + 5 = 175)."""
        _wizard, _binding, edoc = self._import_fixture("nfcom_discount")
        self.assertEqual(len(edoc.fiscal_line_ids), 1)
        line = edoc.fiscal_line_ids
        self.assertEqual(line.quantity, 2.0)
        self.assertEqual(line.price_unit, 100.0)
        self.assertEqual(line.discount_value, 30.0)
        self.assertEqual(line.other_value, 5.0)
        self.assertAlmostEqual(line.price_gross, 200.0)
        self.assertAlmostEqual(line.fiscal_amount_untaxed, 175.0)

    def test_import_nfcom_vendor_bill_total(self):
        """The vendor bill must keep the line discount and other expenses."""
        account_move = self.env.get("account.move")
        if account_move is None or not hasattr(account_move, "import_fiscal_document"):
            self.skipTest("l10n_br_account is not installed")
        self._skip_without_purchase_journal()
        _wizard, _binding, edoc = self._import_fixture("nfcom_discount")
        move_form = account_move.import_fiscal_document(edoc, move_type="in_invoice")
        move = account_move.browse(move_form.id)
        self.assertEqual(len(move.invoice_line_ids), 1)
        self.assertEqual(move.invoice_line_ids.discount_value, 30.0)
        self.assertEqual(move.invoice_line_ids.other_value, 5.0)
        self.assertAlmostEqual(move.amount_untaxed, 175.0)
        self.assertAlmostEqual(move.amount_total, edoc.fiscal_amount_total)

    def test_import_normal_purposes(self):
        """Normal purposes of every layout map to the Odoo Normal code."""
        for name in ("nf3e", "nfag", "nfgas", "nfcom"):
            with self.subTest(name=name):
                _wizard, _binding, edoc = self._import_fixture(name)
                self.assertEqual(edoc.edoc_purpose, "1")

    def test_import_nfcom_ajuste_purpose(self):
        """finNFCom=4 (ajuste) maps to the Odoo Ajuste code, not Devolução."""
        _wizard, _binding, edoc = self._import_fixture(
            "nfcom",
            replacements=[
                (b"<finNFCom>0</finNFCom>", b"<finNFCom>4</finNFCom>"),
            ],
        )
        self.assertEqual(edoc.edoc_purpose, "3")

    def test_import_purpose_without_equivalent_is_refused(self):
        """Substitution purposes must be rejected, not mapped to another one."""
        for name, old, new in (
            ("nfcom", b"<finNFCom>0</finNFCom>", b"<finNFCom>3</finNFCom>"),
            ("nfag", b"<finNFAg>0</finNFAg>", b"<finNFAg>3</finNFAg>"),
            ("nfgas", b"<finNFGas>0</finNFGas>", b"<finNFGas>3</finNFGas>"),
            ("nf3e", b"<finNF3e>1</finNF3e>", b"<finNF3e>2</finNF3e>"),
        ):
            with self.subTest(name=name):
                xml_bytes = (
                    Path(__file__).parent / "fixtures" / f"{name}.xml"
                ).read_bytes()
                self.assertIn(old, xml_bytes)
                xml_bytes = xml_bytes.replace(old, new)
                wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
                    {
                        "company_id": self.company.id,
                        "file": base64.b64encode(xml_bytes),
                        "file_name": f"{name}.xml",
                    }
                )
                with self.assertRaises(UserError) as error:
                    wizard._onchange_file()
                self.assertIn("no equivalent", str(error.exception))

    def test_reimport_ignores_other_company_document(self):
        """Same access key in another company is not a reason to skip the XML."""
        company_b = self.env["res.company"].create(
            {
                "name": "Import Extra Company B",
                "vat": "53939351000129",
                "currency_id": self.env.ref("base.BRL").id,
            }
        )
        self.env.user.write({"company_ids": [(4, company_b.id)]})
        _wizard, _binding, edoc_a = self._import_fixture("nf3e", company=self.company)
        _wizard, _binding, edoc_b = self._import_fixture("nf3e", company=company_b)
        self.assertNotEqual(edoc_b, edoc_a)
        self.assertEqual(edoc_b.company_id, company_b)
        self.assertTrue(edoc_b.imported_document)
        self.assertEqual(len(edoc_b.fiscal_line_ids), 1)
        self.assertEqual(edoc_a.company_id, self.company)
        self.assertEqual(len(edoc_a.fiscal_line_ids), 1)
        _wizard, _binding, edoc_b_again = self._import_fixture(
            "nf3e", company=company_b
        )
        self.assertEqual(edoc_b_again, edoc_b)

    def test_import_ignores_preliminary_document(self):
        """A preliminary document with the same key must not absorb the XML."""
        preliminary = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_66").id,
                "document_key": "41241142124473000199661230000000011098765432",
                "fiscal_operation_id": self.operation.id,
                "imported_document": False,
            }
        )
        self.assertEqual(
            preliminary.fiscal_line_ids, self.env["l10n_br_fiscal.document.line"]
        )
        _wizard, _binding, edoc = self._import_fixture("nf3e")
        self.assertNotEqual(edoc, preliminary)
        self.assertTrue(edoc.imported_document)
        self.assertEqual(len(edoc.fiscal_line_ids), 1)
        self.assertEqual(edoc.fiscal_line_ids.name, "produto teste")
        self.assertFalse(preliminary.fiscal_line_ids)
        self.assertFalse(preliminary.imported_document)
