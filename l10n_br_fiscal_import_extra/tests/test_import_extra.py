# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import base64
from pathlib import Path

from odoo import fields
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
        cls.product_energy = cls._create_product("CONSUMO", "Energia")
        cls.product_water = cls._create_product("AGUA", "Água")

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
        return cls.env["product.product"].create(
            {
                "name": name,
                "default_code": code,
                "purchase_ok": True,
                "uom_id": cls.uom.id,
                "uom_po_id": cls.uom.id,
            }
        )

    def _import_fixture(self, name):
        xml_bytes = (Path(__file__).parent / "fixtures" / f"{name}.xml").read_bytes()
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "file": base64.b64encode(xml_bytes),
                "file_name": f"{name}.xml",
            }
        )
        wizard._onchange_file()
        if name == "nfag":
            # NFAg has no CFOP from which to infer the fiscal operation.
            self.assertFalse(wizard.fiscal_operation_id)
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
        self.assertEqual(wizard.amount_total, {"66": 23.0, "75": 60.0}[model])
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
            edoc.document_date, fields.Datetime.to_datetime("2025-03-17 15:48:20")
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
            edoc.document_date, fields.Datetime.to_datetime("2026-11-20 10:15:00")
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

    def test_reimport_is_idempotent(self):
        _wizard, _binding, nf3e = self._import_fixture("nf3e")
        _wizard, _binding, nf3e_again = self._import_fixture("nf3e")
        self.assertEqual(nf3e_again, nf3e)

        _wizard, _binding, nfag = self._import_fixture("nfag")
        _wizard, _binding, nfag_again = self._import_fixture("nfag")
        self.assertEqual(nfag_again, nfag)

    def test_import_vendor_bill_when_account_is_installed(self):
        account_move = self.env.get("account.move")
        if account_move is None or not hasattr(account_move, "import_fiscal_document"):
            self.skipTest("l10n_br_account is not installed")
        _wizard, _binding, edoc = self._import_fixture("nf3e")
        move_form = account_move.import_fiscal_document(edoc, move_type="in_invoice")
        move = account_move.browse(move_form.id)
        self.assertTrue(move.exists())
        self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(move.fiscal_document_id, edoc)
        self.assertEqual(len(move.invoice_line_ids), 1)
        self.assertEqual(move.invoice_line_ids.product_id, self.product_energy)
