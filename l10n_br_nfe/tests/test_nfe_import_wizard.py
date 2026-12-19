import base64
import os
import re
from unittest.mock import MagicMock, patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons import l10n_br_nfe

from ..wizards.document_import_wizard import DocumentImportWizard


@tagged("post_install", "-at_install")
class NFeImportWizardTest(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        def test_xml_path(filename):
            return os.path.join(
                l10n_br_nfe.__path__[0],
                "tests",
                "nfe",
                "v4_00",
                "leiauteNFe",
                filename,
            )

        path_1 = test_xml_path("NFe35200181583054000129550010000000052062777166.xml")
        with open(path_1, "rb") as f:
            cls.xml_1 = f.read()

        cls.wizard = False
        cls.product_1 = cls.env["product.product"].create({"name": "Product Test 1"})
        cls.partner_1 = cls.env["res.partner"].create({"name": "Partner Test 1"})

    def _prepare_wizard(self, xml):
        self.wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.env.ref("base.main_company").id,
                "file": base64.b64encode(xml),
            }
        )
        self.wizard._onchange_file()

    def check_edoc(self, edoc):
        self.assertEqual(
            len(self.wizard.imported_products_ids),
            len(edoc.fiscal_line_ids),
        )
        self.assertTrue(edoc.partner_id)
        self.assertEqual(
            self.wizard.issuer_partner_id.vat,
            edoc.partner_id.vat,
        )
        self.assertEqual(
            self.wizard.issuer_partner_id.name,
            edoc.partner_id.name,
        )

    def test_import_nfe_xml(self):
        xml = "dummy"
        with (
            self.assertRaises(UserError),
            mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard"),
        ):
            self._prepare_wizard(xml.encode("utf-8"))

        mock_document = MagicMock(spec=["modelo_documento"])
        mock_document.modelo_documento = "65"
        with (
            patch.object(
                DocumentImportWizard,
                "_extract_binding_data",
                return_value=mock_document,
            ),
            self.assertRaises(TypeError),
        ):
            self.wizard._check_xml_data(self.wizard._parse_file())

        self._prepare_wizard(self.xml_1)
        self.wizard._import_edoc()

        self.check_edoc(self.wizard.document_id)

        first_imported_product = self.wizard.imported_products_ids[0]

        self.assertEqual(
            self.wizard.document_key,
            "3520 0181 5830 5400 0129 5500 1000 0000 0520 6277 7166",
        )
        self.assertEqual(self.wizard.document_number, "5")
        self.assertEqual(self.wizard.document_serie, "1")
        self.assertEqual(self.wizard.issuer_partner_id.vat, "81583054000129")
        self.assertEqual(
            self.wizard.issuer_partner_id.vat_formatted_cnpj, "81.583.054/0001-29"
        )
        self.assertEqual(self.wizard.issuer_partner_id.name, "Empresa Lucro Presumido")
        self.assertEqual(
            self.wizard.partner_id,
            self.env.ref("l10n_br_base.lucro_presumido_partner"),
        )
        self.assertEqual(
            f"[{first_imported_product.product_code}] "
            f"{first_imported_product.product_name}",
            "[E-COM11] Cabinet with Doors",
        )
        self.assertEqual(first_imported_product.uom_com, "UNID")
        self.assertEqual(first_imported_product.quantity_com, 1)
        self.assertEqual(first_imported_product.price_unit_com, 14)
        self.assertEqual(first_imported_product.uom_trib, "UNID")
        self.assertEqual(first_imported_product.quantity_trib, 1)
        self.assertEqual(first_imported_product.price_unit_trib, 14)
        self.assertEqual(first_imported_product.total, 14)

    def test_fiscal_operation_from_issuer_cfop(self):
        self._prepare_wizard(self.xml_1)

        self.assertEqual(self.wizard.fiscal_operation_type, "in")
        self.assertTrue(self.wizard.fiscal_operation_id)
        self.assertEqual(self.wizard.fiscal_operation_id.fiscal_operation_type, "in")

    def test_counterpart_cfop_code(self):
        wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        self.assertEqual(wizard._counterpart_cfop_code("5102", "in"), "1102")
        self.assertEqual(wizard._counterpart_cfop_code("6102", "in"), "2102")
        self.assertEqual(wizard._counterpart_cfop_code("7102", "in"), "3102")
        self.assertEqual(wizard._counterpart_cfop_code("5102", "out"), "5102")
        self.assertFalse(wizard._counterpart_cfop_code("1102", "in"))

    def test_an_inbound_cfop_has_no_counterpart_to_look_for(self):
        """A note issued against us already carries our own CFOP, and there is no
        issuer operation to translate: the search has nothing to run on."""
        wizard = self.env["l10n_br_fiscal.document.import.wizard"]

        self.assertFalse(wizard._find_fiscal_operation_line("1102", "Compra", "in"))

    def test_the_operation_whose_name_matches_the_nature_wins(self):
        """Several operations can share the CFOP, and the natureza da operacao of
        the file is what tells them apart."""
        wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        first = wizard._find_fiscal_operation_line("5102", False, "in")
        self.assertTrue(first, "no approved operation line answers CFOP 1102")
        # A later operation with the same CFOP: the plain search does not
        # return it, so only the tie-break by name can.
        operation = self.env["l10n_br_fiscal.operation"].create(
            {
                "code": "TEST-IMPORT-IN",
                "name": "Same CFOP as the first one",
                "fiscal_operation_type": "in",
                "fiscal_type": "purchase",
            }
        )
        self.env["l10n_br_fiscal.operation.line"].create(
            {
                "fiscal_operation_id": operation.id,
                "name": "Same CFOP as the first one",
                "cfop_internal_id": self.env["l10n_br_fiscal.cfop"]
                .search([("code", "=", "1102")], limit=1)
                .id,
            }
        )
        operation.action_approve()

        named = wizard._find_fiscal_operation_line("5102", operation.name, "in")

        self.assertNotEqual(first.fiscal_operation_id, operation)
        self.assertEqual(named.fiscal_operation_id, operation)

    def test_create_edoc_from_xml(self):
        self._prepare_wizard(self.xml_1)

        self.wizard.partner_id = False
        binding, edoc = self.wizard._create_edoc_from_file()
        self.assertEqual(self.wizard.partner_id, edoc.partner_id)

        self.check_edoc(edoc)

    def test_create_edoc_ibs_cbs_rate_reduction(self):
        """A reduced rate item (CST 200, cClassTrib 200047 with a 40% gRed)
        keeps the XML tax classification after the fiscal operation is set,
        as the taxes do, and gets the reduced IBS/CBS taxes."""
        reduced_ibscbs = (
            b"<IBSCBS><CST>200</CST><cClassTrib>200047</cClassTrib><gIBSCBS>"
            b"<vBC>14.00</vBC>"
            b"<gIBSUF><pIBSUF>0.1000</pIBSUF>"
            b"<gRed><pRedAliq>40.0000</pRedAliq><pAliqEfet>0.0600</pAliqEfet></gRed>"
            b"<vIBSUF>0.01</vIBSUF></gIBSUF>"
            b"<gIBSMun><pIBSMun>0.0000</pIBSMun>"
            b"<gRed><pRedAliq>40.0000</pRedAliq><pAliqEfet>0.0000</pAliqEfet></gRed>"
            b"<vIBSMun>0.00</vIBSMun></gIBSMun>"
            b"<vIBS>0.01</vIBS>"
            b"<gCBS><pCBS>0.9000</pCBS>"
            b"<gRed><pRedAliq>40.0000</pRedAliq><pAliqEfet>0.5400</pAliqEfet></gRed>"
            b"<vCBS>0.08</vCBS></gCBS>"
            b"</gIBSCBS></IBSCBS>"
        )
        xml = re.sub(rb"<IBSCBS>.*?</IBSCBS>", reduced_ibscbs, self.xml_1, flags=re.S)
        self._prepare_wizard(xml)

        binding, edoc = self.wizard._create_edoc_from_file()

        line = edoc.fiscal_line_ids
        self.assertEqual(
            line.tax_classification_id,
            self.env.ref("l10n_br_fiscal.tax_classification_200047"),
        )
        self.assertEqual(
            line.ibs_tax_id, self.env.ref("l10n_br_fiscal.tax_ibs_0_1_red_40")
        )
        self.assertEqual(
            line.cbs_tax_id, self.env.ref("l10n_br_fiscal.tax_cbs_0_9_red_40")
        )
        self.assertAlmostEqual(line.ibs_value, 0.01, places=2)
        self.assertAlmostEqual(line.cbs_value, 0.08, places=2)
        self.assertEqual(line.ibs_reduction, 40.0)
        self.assertEqual(line.cbs_reduction, 40.0)

    def test_imported_document_view_xml_and_pdf(self):
        """Ver XML and Ver PDF must work on a document imported from a
        supplier XML, without an authorization event."""
        self._prepare_wizard(self.xml_1)
        binding, edoc = self.wizard._create_edoc_from_file()

        self.assertFalse(edoc.authorization_event_id)
        self.assertTrue(edoc.original_xml_file_id)
        self.assertEqual(
            base64.b64decode(edoc.original_xml_file_id.datas),
            self.xml_1,
        )
        state_edoc = edoc.state_edoc

        action = edoc.view_xml()
        self.assertIn(str(edoc.original_xml_file_id.id), action["url"])

        action = edoc.view_pdf()
        self.assertTrue(edoc.file_report_id)
        self.assertIn(str(edoc.file_report_id.id), action["url"])
        self.assertTrue(base64.b64decode(edoc.file_report_id.datas).startswith(b"%PDF"))

        self.assertFalse(edoc.authorization_event_id)
        self.assertEqual(edoc.state_edoc, state_edoc)

    def FIXME_test_set_fiscal_operation_type(self):
        self._prepare_wizard(self.xml_1)

        doc = self.wizard._document_key_from_binding(self.wizard._parse_file())
        origin_company = self.wizard.company_id

        doc_company_id = self.env["res.company"].search(
            [("cnpj_cpf_stripped", "=", re.sub("[^0-9]", "", doc.cnpj_cpf_emitente))],
            limit=1,
        )
        self.wizard.company_id = doc_company_id
        self.wizard._set_fiscal_operation_type()
        self.assertEqual(self.wizard.fiscal_operation_type, "out")

        self.wizard.company_id = origin_company
        self.wizard._set_fiscal_operation_type()
        self.assertEqual(self.wizard.fiscal_operation_type, "in")

    def test_imported_products(self):
        self._prepare_wizard(self.xml_1)
        self.wizard._import_edoc()
        first_product = self.wizard.imported_products_ids[0]
        old_product_id = first_product.product_id

        first_product.product_id = False
        first_product.product_name = False
        first_product.product_code = "???"
        first_product.product_supplier_id = False
        first_product._find_or_create_product_supplierinfo()
        self.assertFalse(first_product.product_supplier_id)

        first_product.product_id = old_product_id
        self.assertNotEqual(first_product.product_id, self.product_1)
        # The fiscal profile imports the XML without purchase access rights
        fiscal_user = self.env["res.users"].create(
            {
                "name": "Fiscal importer",
                "login": "fiscal_importer",
                "groups_id": [
                    Command.set(
                        [
                            self.env.ref("base.group_user").id,
                            self.env.ref("l10n_br_fiscal.group_manager").id,
                            self.env.ref("l10n_br_nfe.group_manager").id,
                        ]
                    )
                ],
            }
        )
        first_product.with_user(fiscal_user)._find_or_create_product_supplierinfo()
        self.assertIn(first_product.product_supplier_id, old_product_id.seller_ids)

        self.wizard.partner_id = self.partner_1
        first_product.product_supplier_id = self.env["product.supplierinfo"].create(
            {
                "product_id": self.product_1.id,
                "partner_id": self.partner_1.id,
                "partner_uom_id": self.env["uom.uom"].search([], limit=1).id,
                "price": 100,
            }
        )
        wiz_supplier_id = first_product.product_supplier_id

        first_product.with_user(fiscal_user)._find_or_create_product_supplierinfo()
        self.assertEqual(wiz_supplier_id.product_id, first_product.product_id)
        self.assertEqual(wiz_supplier_id.partner_uom_id, first_product.uom_internal)
        self.assertEqual(wiz_supplier_id.product_name, first_product.product_name)

    def test_match_xml_product(self):
        self._prepare_wizard(self.xml_1)

        xml = self.wizard._parse_file()
        xml_product_1 = xml.infNFe.det[0].prod
        prod_id = self.wizard._match_product(xml_product_1)
        self.assertEqual(prod_id, self.env.ref("product.product_product_10"))

        prod_code = self.env["product.product"].create(
            {
                "name": "TEST1",
                "default_code": "TEST123",
            }
        )

        mock_code = MagicMock(spec=["cProd"])
        mock_code.cProd = "TEST123"
        prod_id = self.wizard._match_product(mock_code)

        mock_code = MagicMock(spec=["cProd"])
        mock_code.cProd = "TEST123"
        prod_id = self.wizard._match_product(mock_code)
        self.assertEqual(prod_id, prod_code)

        prod_code.unlink()
        prod_barcode = self.env["product.product"].create(
            {"name": "TEST2", "barcode": "123456789123"}
        )
        mock_barcode = MagicMock(spec=["cEANTrib"])
        mock_barcode.cProd = False
        mock_barcode.cEANTrib = "123456789123"
        prod_id = self.wizard._match_product(mock_barcode)
        self.assertEqual(prod_id, prod_barcode)

        prod_barcode.unlink()
        prod_id = self.wizard._match_product(MagicMock())
        self.assertFalse(prod_id)

    def test_match_product_by_purchase(self):
        """The purchase-order priority match is a soft dependency on
        l10n_br_purchase (which adds partner_order/partner_order_line to
        purchase.order.line). It must be a no-op when those fields are absent,
        so _match_product falls back to supplierinfo/default_code/barcode."""
        self._prepare_wizard(self.xml_1)
        pol = self.env.get("purchase.order.line")
        has_fields = pol is not None and "partner_order" in pol._fields
        mock = MagicMock()
        mock.xPed = "NONEXISTENT-PO-REF"
        mock.nItemPed = "999"
        # No PO references this xPed (and/or l10n_br_purchase absent) -> no
        # match, and crucially no crash on a missing field.
        self.assertFalse(self.wizard._match_product_by_purchase(mock))
        if not has_fields:
            # guard short-circuits before any purchase.order.line search
            self.assertFalse(
                self.wizard._match_product_by_purchase(
                    self.wizard._parse_file().infNFe.det[0].prod
                )
            )

    def test_import_nfe_created_product_uom_from_xml(self):
        """A product created during import gets its unit from the XML uCom.

        The fiscal line's uom is computed from the product, but for a product
        created during the import that computation runs before the product's
        units are resolved, so the wizard must fall back to the unit it
        matched from the XML uCom/uTrib. Otherwise ``_check_document_import``
        rejects the document with "no unit of measure".
        """
        self._prepare_wizard(self.xml_1)
        self.wizard.allow_product_creation = True
        self.wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        _binding, edoc = self.wizard._import_edoc()
        if hasattr(edoc, "_check_document_import"):
            # integrity guard lives in l10n_br_account, which l10n_br_nfe
            # does not depend on: skip it when the module is not installed
            edoc._check_document_import()  # must not raise
        self.assertTrue(edoc.fiscal_line_ids)
        for line in edoc.fiscal_line_ids:
            self.assertTrue(
                line.uom_id, "created-product line must get a uom from the XML"
            )
            self.assertTrue(
                line.product_id.uom_id,
                "product created during import must get the XML unit",
            )

    def _xml_two_new_items(self):
        """The test NF-e with two items that match no product (the one of the
        XML is in the demo data), so the import really creates them."""
        xml = self.xml_1.decode()
        start = xml.index('<det nItem="1">')
        end = xml.index("</det>") + len("</det>")
        det = xml[start:end]
        items = [
            det.replace("<cProd>E-COM11</cProd>", "<cProd>TEST-USE-07</cProd>").replace(
                "<xProd>Cabinet with Doors</xProd>",
                "<xProd>Coffee for the office</xProd>",
            ),
            det.replace('nItem="1"', 'nItem="2"')
            .replace("<cProd>E-COM11</cProd>", "<cProd>TEST-RESALE-00</cProd>")
            .replace(
                "<xProd>Cabinet with Doors</xProd>",
                "<xProd>Shelf for resale</xProd>",
            ),
        ]
        return (xml[:start] + "".join(items) + xml[end:]).encode()

    def test_import_nfe_created_product_fiscal_type(self):
        """The products created by the import get the product fiscal type of
        the operation line chosen for their item, so a purchase that mixes
        purposes gets the right line (and CFOP) on each item."""
        line_use = self.env.ref("l10n_br_fiscal.fo_compras_compras_uso_consumo")
        line_resale = self.env.ref("l10n_br_fiscal.fo_compras_compras_comercializacao")
        self._prepare_wizard(self._xml_two_new_items())
        self.wizard.allow_product_creation = True
        self.wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        # the default line is proposed to every item without a product
        self.wizard.created_product_operation_line_id = line_use
        self.wizard._onchange_created_product_operation_line_id()
        items = self.wizard.imported_products_ids
        self.assertEqual(len(items), 2)
        self.assertEqual(items.operation_line_id, line_use)
        # and changed on the item bought for resale
        items.filtered(
            lambda i: i.product_code == "TEST-RESALE-00"
        ).operation_line_id = line_resale

        _binding, edoc = self.wizard._import_edoc()
        lines = {line.product_id.name: line for line in edoc.fiscal_line_ids}
        self.assertEqual(lines["Coffee for the office"].product_id.fiscal_type, "07")
        self.assertEqual(
            lines["Coffee for the office"].fiscal_operation_line_id, line_use
        )
        self.assertEqual(lines["Shelf for resale"].product_id.fiscal_type, "00")
        self.assertEqual(
            lines["Shelf for resale"].fiscal_operation_line_id, line_resale
        )

    def test_import_nfe_operation_line_of_other_operation(self):
        """Changing the fiscal operation drops a default line of another one."""
        self._prepare_wizard(self._xml_two_new_items())
        self.wizard.allow_product_creation = True
        self.wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        self.wizard.created_product_operation_line_id = self.env.ref(
            "l10n_br_fiscal.fo_compras_compras_uso_consumo"
        )
        self.wizard._onchange_created_product_operation_line_id()
        self.wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        self.wizard._onchange_fiscal_operation_id_operation_lines()
        self.assertFalse(self.wizard.created_product_operation_line_id)
        self.assertFalse(self.wizard.imported_products_ids.operation_line_id)

    def test__parse_xml(self):
        self._prepare_wizard(self.xml_1)

        first_product = self.wizard.imported_products_ids[0]
        first_product.new_cfop_id = self.env.ref("l10n_br_fiscal.cfop_5111").id

        xml = self.wizard._parse_file()
        first_xml_product = xml.infNFe.det[0].prod
        self.assertEqual(first_xml_product.CFOP, "5111")

        mock_prod = MagicMock(spec=["imposto"])
        mock_prod.imposto.ICMS.ICMS60.pICMS = 60
        mock_prod.imposto.ICMS.ICMS60.vICMS = 100
        mock_prod.imposto.IPI.IPITrib.pIPI = 5
        mock_prod.imposto.IPI.IPITrib.vIPI = 100
        taxes = self.wizard._get_taxes_from_xml_product(mock_prod)

        self.assertEqual(taxes["pICMS"], 60)
        self.assertEqual(taxes["vICMS"], 100)
        self.assertEqual(taxes["pIPI"], 5)
        self.assertEqual(taxes["vIPI"], 100)
        self.assertEqual(self.wizard.amount_total, 14.00)

    def _hide_issuer(self):
        """The issuer of the test NF-e is a demo company: give its partner
        another CNPJ so the import sees an unregistered supplier."""
        issuer = self.env["res.partner"].search(
            [("vat", "in", ["81583054000129", "81.583.054/0001-29"])]
        )
        self.assertTrue(issuer)
        issuer.vat = "11.222.333/0001-81"
        return issuer

    def test_suggest_issuer_fiscal_profile(self):
        """The supplier profile comes from the issuer's IE and CRT."""
        wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        cases = [
            ("078016350838", "3", "partner_fiscal_profile_cnt"),
            ("078016350838", "1", "partner_fiscal_profile_snc"),
            ("078016350838", "4", "partner_fiscal_profile_snc"),
            ("ISENTO", "3", "partner_fiscal_profile_int"),
            ("ISENTO", "1", "partner_fiscal_profile_sni"),
        ]
        for ie, crt, xmlid in cases:
            self.assertEqual(
                wizard._suggest_issuer_fiscal_profile(ie, crt),
                self.env.ref(f"l10n_br_fiscal.{xmlid}"),
                f"IE {ie} CRT {crt}",
            )
        self.assertFalse(wizard._suggest_issuer_fiscal_profile(False, "3"))

    def test_import_new_supplier_fiscal_profile(self):
        """An unregistered supplier is created with the profile of the wizard,
        suggested from the XML or chosen by the user, keeping the XML CRT."""
        issuer = self._hide_issuer()
        self._prepare_wizard(self.xml_1)
        cnt = self.env.ref("l10n_br_fiscal.partner_fiscal_profile_cnt")
        snc = self.env.ref("l10n_br_fiscal.partner_fiscal_profile_snc")
        self.assertTrue(self.wizard.show_issuer_fiscal_profile)
        self.assertEqual(self.wizard.issuer_suggested_profile_id, cnt)
        self.assertEqual(self.wizard.issuer_fiscal_profile_id, cnt)
        self.assertIn("078016350838", self.wizard.issuer_profile_warning)
        self.wizard.issuer_fiscal_profile_id = snc
        self.assertNotIn("078016350838", self.wizard.issuer_profile_warning)

        _binding, edoc = self.wizard._import_edoc()
        supplier = edoc.partner_id
        self.assertNotIn(supplier, issuer)
        self.assertEqual(re.sub(r"\D", "", supplier.vat), "81583054000129")
        self.assertEqual(supplier.fiscal_profile_id, snc)
        self.assertEqual(supplier.ind_ie_dest, "1")
        self.assertEqual(supplier.tax_framework, "3")

    def test_import_registered_supplier_keeps_fiscal_profile(self):
        """A registered supplier is neither shown nor changed by the wizard."""
        self._prepare_wizard(self.xml_1)
        supplier = self.wizard.issuer_partner_id
        profile = supplier.fiscal_profile_id
        self.assertFalse(self.wizard.show_issuer_fiscal_profile)
        self.assertFalse(self.wizard.issuer_profile_warning)
        self.assertFalse(self.wizard.issuer_fiscal_profile_id)
        _binding, edoc = self.wizard._import_edoc()
        self.assertEqual(edoc.partner_id, supplier)
        self.assertEqual(supplier.fiscal_profile_id, profile)
