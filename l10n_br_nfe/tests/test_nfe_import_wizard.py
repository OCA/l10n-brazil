import base64
import functools
import os
import re
import unittest
from unittest.mock import MagicMock, patch

from odoo import Command, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger

from odoo.addons import l10n_br_nfe

from ..wizards.document_import_wizard import DocumentImportWizard


def needs_import_match(func):
    """Skip a test when the optional match module is not installed."""

    @functools.wraps(func)
    def wrapper(self, *args, **kwargs):
        line_model = self.env["l10n_br_fiscal.document.import.wizard.line"]
        if "match_source_id" not in line_model._fields:
            raise unittest.SkipTest("l10n_br_fiscal_edi_import_match is not installed")
        return func(self, *args, **kwargs)

    return wrapper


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

    def _prepare_wizard(self, xml, company=None):
        if company is None:
            company = self.env.ref("base.main_company")
        self.wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": company.id,
                "file": base64.b64encode(xml),
            }
        )
        self.wizard._onchange_file()
        return self.wizard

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

    def test_received_nfe_uses_the_company_operation_when_set(self):
        company = self.env.ref("l10n_br_base.empresa_simples_nacional")
        self.assertFalse(company.nfe_import_fiscal_operation_id)
        guessed = self._prepare_wizard(self.xml_1, company).fiscal_operation_id
        operation = self.env.ref("l10n_br_fiscal.fo_entrada_remessa")
        self.assertEqual(operation.fiscal_operation_type, "in")
        self.assertNotEqual(operation, guessed)
        company.nfe_import_fiscal_operation_id = operation
        wizard = self._prepare_wizard(self.xml_1, company)
        self.assertEqual(wizard.fiscal_operation_type, "in")
        self.assertEqual(wizard.fiscal_operation_id, operation)
        wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        _binding, edoc = wizard._create_edoc_from_file()
        self.assertEqual(
            edoc.fiscal_operation_id, self.env.ref("l10n_br_fiscal.fo_compras")
        )

    def test_an_outgoing_nfe_ignores_the_import_operation(self):
        company = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        operation = self.env.ref("l10n_br_fiscal.fo_entrada_remessa")
        company.nfe_import_fiscal_operation_id = operation
        wizard = self._prepare_wizard(self.xml_1, company)
        self.assertEqual(wizard.fiscal_operation_type, "out")
        self.assertNotEqual(wizard.fiscal_operation_id, operation)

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
        """xPed/nItemPed map to the buyer's purchase order reference and the
        1-based line POSITION (``sequence`` defaults to 10 for every
        interface-created line and cannot be used). When purchase is absent it
        must no-op so _match_product falls back to
        supplierinfo/default_code/barcode."""
        self._prepare_wizard(self.xml_1)
        pol_model = self.env.get("purchase.order.line")

        mock = MagicMock()
        mock.xPed = "NONEXISTENT-PO-REF"
        mock.nItemPed = "999"
        # No PO references this xPed (and/or purchase absent) -> no match,
        # and crucially no crash on a missing model.
        self.assertFalse(self.wizard._match_product_by_purchase(mock))

        if pol_model is None:
            # guard short-circuits before any purchase.order.line search
            self.assertFalse(
                self.wizard._match_product_by_purchase(
                    self.wizard._parse_file().infNFe.det[0].prod
                )
            )
            return

        company = self.env.ref("base.main_company")
        partner = self.env["res.partner"].create({"name": "Vendor PO"})
        first_product = self.env["product.product"].create({"name": "PO Product 1"})
        second_product = self.env["product.product"].create({"name": "PO Product 2"})
        order = self.env["purchase.order"].create(
            {"partner_id": partner.id, "company_id": company.id}
        )
        for product in (first_product, second_product):
            self.env["purchase.order.line"].create(
                {
                    "order_id": order.id,
                    "product_id": product.id,
                    "name": product.name,
                    "product_qty": 1.0,
                    "price_unit": 10.0,
                    "date_planned": fields.Datetime.now(),
                }
            )
        self.wizard.issuer_partner_id = partner
        self.wizard.company_id = company

        # nItemPed is the 1-based line position, not the (10, 10, ...) sequence.
        mock = MagicMock()
        mock.xPed = order.name
        mock.nItemPed = "1"
        self.assertEqual(self.wizard._match_product_by_purchase(mock), first_product)
        mock.nItemPed = "2"
        self.assertEqual(self.wizard._match_product_by_purchase(mock), second_product)

        # the buyer's vendor reference (partner_ref) also matches xPed.
        order.partner_ref = "SUPPLIER-PO-REF"
        mock = MagicMock()
        mock.xPed = "SUPPLIER-PO-REF"
        mock.nItemPed = "2"
        self.assertEqual(self.wizard._match_product_by_purchase(mock), second_product)

        # an out-of-range nItemPed falls back to the cProd disambiguation.
        second_product.default_code = "COD-2"
        mock = MagicMock()
        mock.xPed = order.name
        mock.nItemPed = "99"
        mock.cProd = "COD-2"
        mock.cEANTrib = None
        self.assertEqual(self.wizard._match_product_by_purchase(mock), second_product)

        # a purchase order in another company must not match (multi-company).
        other_company = self.env["res.company"].create(
            {"name": "Other Co", "currency_id": company.currency_id.id}
        )
        foreign_order = self.env["purchase.order"].create(
            {"partner_id": partner.id, "company_id": other_company.id}
        )
        self.env["purchase.order.line"].create(
            {
                "order_id": foreign_order.id,
                "product_id": first_product.id,
                "name": first_product.name,
                "product_qty": 1.0,
                "price_unit": 10.0,
                "date_planned": fields.Datetime.now(),
            }
        )
        foreign_order.partner_ref = "FOREIGN-COMPANY-REF"
        mock = MagicMock()
        mock.xPed = "FOREIGN-COMPANY-REF"
        mock.nItemPed = "1"
        self.assertFalse(self.wizard._match_product_by_purchase(mock))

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

    def test_cfop_warning(self):
        """The wizard line flags a CFOP whose scope (intra/interstate) is
        inconsistent with the real issuer/company geography."""
        sp = self.env.ref("base.state_br_sp")
        rj = self.env.ref("base.state_br_rj")
        company = self.env.ref("base.main_company")
        company.state_id = sp
        issuer = self.env["res.partner"].create(
            {"name": "Issuer SP", "state_id": sp.id}
        )
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": company.id, "issuer_partner_id": issuer.id}
        )
        line = self.env["l10n_br_fiscal.document.import.wizard.line"].create(
            {"import_xml_id": wizard.id}
        )

        # interstate CFOP but both parties in SP -> warn
        line.cfop_xml = "6101"
        self.assertTrue(line.cfop_warning)

        # intrastate CFOP and both parties in SP -> no warning
        line.cfop_xml = "1101"
        self.assertFalse(line.cfop_warning)

        # issuer now in RJ: intrastate CFOP is inconsistent -> warn
        issuer.state_id = rj
        line._compute_cfop_warning()
        self.assertTrue(line.cfop_warning)

        # interstate CFOP with issuer RJ / company SP -> consistent, no warning
        line.cfop_xml = "6101"
        line._compute_cfop_warning()
        self.assertFalse(line.cfop_warning)

    # ------------------------------------------------------------------
    # Match source candidates (open PO lines / pending incoming moves)
    # ------------------------------------------------------------------

    def _create_xml_issuer_supplier(self):
        """Partner matching the xml_1 issuer CNPJ so the wizard links it
        during _onchange_file (preselection happens at parse time). Reused
        when demo data already carries that CNPJ."""
        supplier = self.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", "81583054000129")], limit=1
        )
        if not supplier:
            supplier = self.env["res.partner"].create(
                {"name": "XML Issuer Supplier", "vat": "81.583.054/0001-29"}
            )
        return supplier

    def _get_xml_product(self, **vals):
        """Product matching the xml_1 first-line product (code E-COM11).
        Reused when it already exists — some environments enforce
        a unique default_code."""
        product = self.env["product.product"].search(
            [("default_code", "=", "E-COM11")], limit=1
        )
        if not product:
            product = self.env["product.product"].create(
                dict(
                    {
                        "name": "Cabinet with Doors",
                        "default_code": "E-COM11",
                        "purchase_ok": True,
                    },
                    **vals,
                )
            )
        return product

    def _create_confirmed_po(self, partner, products):
        company = self.env.ref("base.main_company")
        order = self.env["purchase.order"].create(
            {"partner_id": partner.id, "company_id": company.id}
        )
        if (
            "fiscal_operation_id" in order._fields
            and company.purchase_fiscal_operation_id
        ):
            # l10n_br_purchase installed: the fiscal operation is required to
            # confirm the order
            order.fiscal_operation_id = company.purchase_fiscal_operation_id
        for product in products:
            self.env["purchase.order.line"].create(
                {
                    "order_id": order.id,
                    "product_id": product.id,
                    "name": product.name,
                    "product_qty": 2.0,
                    "price_unit": 10.0,
                    "date_planned": fields.Datetime.now(),
                }
            )
        order.with_context(tracking_disable=True).button_confirm()
        return order

    @needs_import_match
    def test_match_source_preselection_and_writeback(self):
        """A single open PO line for the XML product is preselected as the
        match source (even when its receipt move exists too), sets the
        product, and the import writes the canonical (PO name, line position)
        key onto the fiscal line — synthesizing the xPed/nItemPed the
        supplier XML didn't send, for the later bill matching."""
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._get_xml_product()
        order = self._create_confirmed_po(supplier, [product])

        self._prepare_wizard(self.xml_1)
        self.assertTrue(self.wizard.match_source_available)
        line = self.wizard.imported_products_ids[0]
        self.assertTrue(line.match_source_id)
        source = line.match_source_id
        # the PO line wins over the receipt move it produced: it is the line
        # the operator ordered, and the reference written on the bill derives
        # from it either way
        self.assertEqual(source.source_type, "po_line")
        self.assertEqual(source.id, order.order_line.id)
        self.assertEqual(line.product_id, product)
        self.assertEqual(line.uom_internal, product.uom_id)

        self.wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        _binding, edoc = self.wizard._import_edoc()
        fiscal_line = edoc.fiscal_line_ids[0]
        self.assertEqual(fiscal_line.partner_order, order.name)
        self.assertEqual(fiscal_line.partner_order_line, "1")

    @needs_import_match
    def test_match_source_ambiguity_no_preselection(self):
        """The same product on two lines of the same PO (or on two POs)
        leaves the match source empty: only the operator can tell which line
        the NFe line is for."""
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._get_xml_product()
        order = self._create_confirmed_po(supplier, [product, product])

        self._prepare_wizard(self.xml_1)
        line = self.wizard.imported_products_ids[0]
        self.assertFalse(line.match_source_id)
        self.assertEqual(line.product_id, product)  # product still matched

        # the dropdown finds the two lines, disambiguated by position
        candidates = self.env[
            "l10n_br_fiscal.document.import.match.candidate"
        ].name_search(order.name)
        labels = [label for _id, label in candidates]
        self.assertTrue(any("#1" in label for label in labels))
        self.assertTrue(any("#2" in label for label in labels))

    @needs_import_match
    def test_nitemped_ignores_the_sections_of_the_order(self):
        """A section or a note is not an item of the document.

        The supplier numbers its items (nItemPed) counting only the products,
        while our position counted every purchase.order.line: in a "section +
        2 products" order nItemPed 1 designated the section and nItemPed 2 the
        first product. As the bill and the receipt derive the same position,
        both sides agreed on the wrong line instead of failing loudly.
        """
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        first_product = self._get_xml_product()
        second_product = self.env["product.product"].create({"name": "PO Product 2"})
        order = self._create_confirmed_po(supplier, [first_product, second_product])
        # the buyer's section sits first, before the two products
        self.env["purchase.order.line"].create(
            {
                "order_id": order.id,
                "display_type": "line_section",
                "name": "Section A",
                "sequence": 1,
                # a display_type line must carry no quantity, and product_qty
                # is NOT NULL on the table (see the CHECK constraint in
                # purchase: price_unit = 0, product_uom_qty = 0, no product)
                "product_qty": 0.0,
                "product_uom_qty": 0.0,
            }
        )

        self._prepare_wizard(self.xml_1)
        mock = MagicMock()
        mock.xPed = order.name
        mock.nItemPed = "1"
        self.assertEqual(self.wizard._match_product_by_purchase(mock), first_product)
        mock.nItemPed = "2"
        self.assertEqual(self.wizard._match_product_by_purchase(mock), second_product)

        # and the SQL position the bill and the receipt keys are built from
        self.env.flush_all()
        candidates = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [("source_type", "=", "po_line"), ("po_ref", "=", order.name)]
        )
        self.assertEqual(sorted(candidates.mapped("po_line_no")), [1, 2])

    def _create_products_with_codes(self, codes):
        return self.env["product.product"].create(
            [{"name": f"Preselect {code}", "default_code": code} for code in codes]
        )

    @needs_import_match
    def test_preselection_ignores_a_foreign_nitemped_and_uses_the_product(self):
        """Some suppliers put their own item id in nItemPed (110349, 111097).

        That designates no line of any order, so the position branch cannot be
        used — but the product the wizard matched identifies the line, and with
        a unique answer the source must be preselected instead of being left to
        the operator.
        """
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        first, second = self._create_products_with_codes(["PRE-A-9001", "PRE-B-9002"])
        order = self._create_confirmed_po(supplier, [first, second])

        self._prepare_wizard(self.xml_1)
        mock = MagicMock()
        mock.xPed = order.name
        mock.nItemPed = "110349"
        mock.cProd = "SUPPLIER-OWN-CODE"
        mock.cEANTrib = "SEM GTIN"
        candidate = self.wizard._match_import_candidate(mock, second)
        self.assertTrue(candidate)
        self.assertEqual(candidate.id, order.order_line[1].id)

    @needs_import_match
    def test_preselection_matches_the_code_inside_the_supplier_reference(self):
        """Suppliers prefix their own code to ours: "111.097 - F148.00001.02".

        The exact comparison misses it, so the containment fallback has to find
        the ordered line: that is the case of a document whose three items got
        no source at all.
        """
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        products = self._create_products_with_codes(
            ["F148.00001.02", "F173.00002.02", "F173.00003.02"]
        )
        order = self._create_confirmed_po(supplier, products)

        self._prepare_wizard(self.xml_1)
        mock = MagicMock()
        mock.xPed = order.name
        mock.nItemPed = "111097"
        mock.cProd = "111.097 - F148.00001.02 - PINO DOBRADICA"
        mock.cEANTrib = "SEM GTIN"
        self.assertEqual(self.wizard._match_po_line(mock), order.order_line[0])

    @needs_import_match
    def test_preselection_stays_empty_when_the_order_repeats_the_product(self):
        """Two lines of the same product: the product hint is ambiguous."""
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._create_products_with_codes(["PRE-DUP-9100"])
        order = self._create_confirmed_po(supplier, [product, product])

        self._prepare_wizard(self.xml_1)
        mock = MagicMock()
        mock.xPed = order.name
        mock.nItemPed = "110349"
        mock.cProd = "SUPPLIER-OWN-CODE"
        mock.cEANTrib = "SEM GTIN"
        self.assertFalse(self.wizard._match_po_line(mock, product))

    @needs_import_match
    def test_a_foreign_nitemped_does_not_flag_a_correct_pick(self):
        """110349 cannot be a position, so it contradicts nothing.

        Comparing it anyway painted a correct pick red, which is worse than no
        warning: the operator learns to ignore the colour.
        """
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        products = self._create_products_with_codes(["PRE-R-9201", "PRE-R-9202"])
        order = self._create_confirmed_po(supplier, products)

        self._prepare_wizard(self.xml_1)
        line = self.wizard.imported_products_ids[0]
        candidate = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [("source_type", "=", "po_line"), ("id", "=", order.order_line[0].id)]
        )
        self.assertTrue(candidate, "the confirmed PO line must be a candidate")
        line.write(
            {
                "product_id": order.order_line[0].product_id.id,
                "document_partner_order": order.name,
                "document_partner_order_line": "110349",
                "match_source_id": candidate.id,
            }
        )
        self.assertFalse(line.match_source_conflict)

        # a plausible position that disagrees is still a conflict
        line.write({"document_partner_order_line": "2"})
        self.assertTrue(line.match_source_conflict)

    @needs_import_match
    def test_the_import_refuses_a_source_selected_twice(self):
        """Two document lines may not claim the same order line.

        The imported reference is (order, position): both bill lines would carry
        it and the bill matching would consume that line's quantity twice.
        """
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        products = self._create_products_with_codes(["PRE-D-9301", "PRE-D-9302"])
        order = self._create_confirmed_po(supplier, products)
        # the candidate model is a SQL view: flush the PO this test created
        self.env.flush_all()
        candidate = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [("source_type", "=", "po_line"), ("id", "=", order.order_line[0].id)]
        )
        self.assertTrue(candidate)

        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": self.env.ref("base.main_company").id}
        )
        line_model = self.env["l10n_br_fiscal.document.import.wizard.line"]
        for name in ("first", "second"):
            line_model.create(
                {
                    "import_xml_id": wizard.id,
                    "product_name": name,
                    "product_id": order.order_line[0].product_id.id,
                    "match_source_id": candidate.id,
                }
            )
        with self.assertRaises(UserError):
            wizard._check_duplicate_match_sources()

    @needs_import_match
    def test_preselection_uses_the_supplier_code_of_another_vendor(self):
        """The supplierinfo may belong to the distributor, not to the issuer.

        Measured on a real invoice: the manufacturer issues it while the codes
        in it are only known on the distributor's supplierinfo, so a lookup
        restricted to the issuer finds nothing and the line kept no source.
        """
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        first, second = self._create_products_with_codes(["PRE-S-9401", "PRE-S-9402"])
        order = self._create_confirmed_po(supplier, [first, second])
        other_vendor = self.env["res.partner"].create({"name": "Distributor"})
        self.env["product.supplierinfo"].create(
            {
                "partner_id": other_vendor.id,
                "product_tmpl_id": second.product_tmpl_id.id,
                "product_id": second.id,
                "product_code": "DIST-CODE-77",
                "price": 10.0,
            }
        )

        self._prepare_wizard(self.xml_1)
        mock = MagicMock()
        mock.xPed = order.name
        mock.nItemPed = "110349"
        mock.cProd = "DIST-CODE-77"
        mock.cEANTrib = "SEM GTIN"
        # the line is still resolved for the product mapping...
        self.assertEqual(self.wizard._match_po_line(mock), order.order_line[1])
        # ...but a supplier code of another vendor is only a suggestion: the
        # match source is not preselected automatically
        product = order.order_line[1].product_id
        self.assertFalse(self.wizard._match_import_candidate(mock, product))
        self.assertFalse(self.wizard._match_import_candidate(mock, None))

    @needs_import_match
    def test_the_candidate_dropdown_keeps_the_po_line_not_its_receipt(self):
        """A PO line and its receipt are one candidate: keep the PO line.

        Offering both doubles the dropdown for nothing — the reference the
        import writes derives from the order line either way.
        """
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        if self.env.get("stock.picking") is None:
            self.skipTest("stock not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._create_products_with_codes(["PRE-C-9501"])
        order = self._create_confirmed_po(supplier, [product])
        if "picking_ids" not in order._fields or not order.picking_ids:
            self.skipTest("purchase_stock not installed")
        self.env.flush_all()

        candidates = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [("partner_id", "=", supplier.id), ("po_ref", "=", order.name)]
        )
        self.assertEqual(len(candidates), 2, "PO line + receipt move expected")
        self._prepare_wizard(self.xml_1)
        collapsed = self.wizard._collapse_candidates(candidates)
        self.assertTrue(collapsed)
        self.assertEqual(collapsed.source_type, "po_line")

    @needs_import_match
    def test_match_source_xped_preselection(self):
        """xPed/nItemPed pin the exact PO line even when the product appears
        on several lines/orders."""
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._get_xml_product()
        order = self._create_confirmed_po(supplier, [product, product])

        self._prepare_wizard(self.xml_1)
        mock = MagicMock()
        mock.xPed = order.name
        mock.nItemPed = "2"
        candidate = self.wizard._match_import_candidate(mock, product)
        self.assertTrue(candidate)
        self.assertEqual(candidate.source_type, "po_line")
        self.assertEqual(candidate.id, order.order_line[1].id)

    @needs_import_match
    def test_match_source_stock_move_candidate(self):
        """A standalone incoming picking (no PO, e.g. simples remessa) shows
        up as a match source candidate with a negative (stock.move) id."""
        if self.env.get("stock.picking") is None:
            self.skipTest("stock module not installed")
        supplier = self._create_xml_issuer_supplier()
        company = self.env.ref("base.main_company")
        product = self._get_xml_product(is_storable=True)
        picking_type = self.env["stock.picking.type"].search(
            [("code", "=", "incoming"), ("company_id", "=", company.id)], limit=1
        )
        dest_location = picking_type.default_location_dest_id
        location_src = self.env.ref("stock.stock_location_suppliers")
        picking = self.env["stock.picking"].create(
            {
                "partner_id": supplier.id,
                "picking_type_id": picking_type.id,
                "location_id": location_src.id,
                "location_dest_id": dest_location.id,
                "move_ids": [
                    Command.create(
                        {
                            "name": product.name,
                            "product_id": product.id,
                            "product_uom_qty": 4.0,
                            "product_uom": product.uom_id.id,
                            "location_id": location_src.id,
                            "location_dest_id": dest_location.id,
                        }
                    )
                ],
            }
        )
        picking.action_confirm()

        candidate = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [
                ("source_type", "=", "stock_move"),
                ("partner_id", "=", supplier.id),
                ("product_id", "=", product.id),
            ]
        )
        self.assertEqual(len(candidate), 1)
        self.assertLess(candidate.id, 0)
        self.assertEqual(candidate.ref_name, picking.name)
        self.assertFalse(candidate.po_ref)
        label = candidate.name_get()[0][1]
        self.assertIn(picking.name, label)
        self.assertIn("E-COM11", label)

    @needs_import_match
    def test_match_source_product_flag_and_star(self):
        """The line tells whether the issuer has candidates for its product
        (match_source_product_matched, drives the row decoration) and the
        dropdown flags those candidates with a leading '*', proposed first
        without restricting the search."""
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._get_xml_product()
        order = self._create_confirmed_po(supplier, [product])

        self._prepare_wizard(self.xml_1)
        line = self.wizard.imported_products_ids[0]
        self.assertTrue(line.match_source_product_matched)

        # candidates of the line's product are starred and come first
        candidates = self.env["l10n_br_fiscal.document.import.match.candidate"]
        with_line_product = candidates.with_context(line_product_id=product.id)
        results = with_line_product.name_search(
            order.name,
            args=[
                ("partner_id", "=", supplier.id),
                ("company_id", "=", self.env.company.id),
            ],
        )
        self.assertTrue(results)
        # the candidate of the line's product is marked and comes first; the
        # mark is doubled when its open quantity also matches the document line
        self.assertTrue(results[0][1].startswith("*"))
        first = candidates.browse(results[0][0])
        self.assertEqual(first._candidate_strength(product.id, first.qty), 2)
        self.assertEqual(first._candidate_strength(product.id, first.qty + 10), 1)
        self.assertEqual(first._candidate_strength(False), 0)
        # without the context key no candidate is starred
        plain = candidates.name_search(
            order.name,
            args=[
                ("partner_id", "=", supplier.id),
                ("company_id", "=", self.env.company.id),
            ],
        )
        self.assertTrue(plain)
        self.assertFalse(any(label.startswith("*") for _id, label in plain))

        # a product with no open candidate at all is flagged as such
        out_of_scope = self.env["product.product"].create(
            {"name": "No Candidate Product", "default_code": "NO-CANDIDATE"}
        )
        # the UI onchange clears the selected source when the product changes,
        # and the server-side constraint enforces the same coherence, so a raw
        # write must clear it too
        line.match_source_id = False
        line.product_id = out_of_scope
        line.invalidate_recordset(["match_source_product_matched"])
        line._compute_match_source_product_matched()
        self.assertFalse(line.match_source_product_matched)

    @needs_import_match
    def test_match_source_empty_without_purchase_and_stock(self):
        """With neither purchase nor stock installed the candidate view is
        empty and the wizard behaves exactly as before (plain product
        picker, no match source)."""
        if (
            self.env.get("purchase.order") is not None
            or self.env.get("stock.move") is not None
        ):
            self.skipTest("purchase/stock installed: empty case not testable here")
        self._prepare_wizard(self.xml_1)
        self.assertFalse(self.wizard.match_source_available)
        self.assertFalse(self.wizard.imported_products_ids.match_source_id)

    # ------------------------------------------------------------------
    # OCA review follow-ups (duplicate XML lines, xPed ambiguity, open qty,
    # server-side validation of the selected source)
    # ------------------------------------------------------------------

    def _duplicate_first_det(self, xml):
        """Return the XML with its first <det> item duplicated.

        The bundled NFe fixtures all carry distinct products, so the
        "supplier split the same product over two invoice lines" scenario —
        the one seen in production — needs its own fixture.
        """
        text = xml.decode("utf-8")
        match = re.search(r"<det\b.*?</det>", text, re.S)
        self.assertTrue(match, "no <det> item found in the test XML")
        duplicated = match.group(0).replace('nItem="1"', 'nItem="2"', 1)
        return (text[: match.end()] + duplicated + text[match.end() :]).encode("utf-8")

    @needs_import_match
    def test_match_source_writeback_duplicate_product_lines(self):
        """The same product on two XML lines, with two DIFFERENT sources
        picked by the operator, must stamp each fiscal line with its own
        reference.

        Regression: the write-back used to index the wizard lines by
        product (a dict), so the last line won and both fiscal lines were
        given the same origin — silently reconciling one of them against
        the wrong receipt.
        """
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._get_xml_product()
        order = self._create_confirmed_po(supplier, [product, product])

        self._prepare_wizard(self._duplicate_first_det(self.xml_1))
        lines = self.wizard.imported_products_ids
        self.assertEqual(len(lines), 2)
        self.assertEqual(set(lines.mapped("product_id")), {product})
        # two identical PO lines for the product = ambiguous: the operator
        # chooses one source per XML line (here deliberately REVERSED, so a
        # "same source on both lines" bug cannot pass by accident)
        sources = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [
                ("source_type", "=", "po_line"),
                ("partner_id", "=", supplier.id),
                ("product_id", "=", product.id),
            ],
            order="line_no",
        )
        self.assertEqual(len(sources), 2)
        lines[0].match_source_id = sources[1]
        lines[1].match_source_id = sources[0]

        self.wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        _binding, edoc = self.wizard._import_edoc()
        self.assertEqual(len(edoc.fiscal_line_ids), 2)
        self.assertEqual(
            edoc.fiscal_line_ids.mapped("partner_order"),
            [order.name, order.name],
        )
        self.assertEqual(
            edoc.fiscal_line_ids.mapped("partner_order_line"),
            ["2", "1"],
            "each fiscal line must carry the reference of ITS own source",
        )

    @needs_import_match
    def test_match_po_line_ambiguous_xped(self):
        """A duplicated xPed must not pick an order arbitrarily: disambiguate
        on the XML item, and leave the source empty when that is not enough."""
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._get_xml_product()
        other = self.env["product.product"].create(
            {"name": "Other XML Product", "default_code": "OTHER-PROD"}
        )
        order_item = self._create_confirmed_po(supplier, [product])
        order_other = self._create_confirmed_po(supplier, [other])
        order_item.partner_ref = "XPED-AMB"
        order_other.partner_ref = "XPED-AMB"

        self._prepare_wizard(self.xml_1)
        mock = MagicMock()
        mock.xPed = "XPED-AMB"
        mock.nItemPed = ""
        mock.cProd = "E-COM11"
        mock.cEANTrib = ""
        # only one of the two orders carries the XML item: that one wins
        self.assertEqual(
            self.wizard._match_po_line(mock),
            order_item.order_line,
        )

        # both orders carry the item: ambiguous, the operator decides
        order_other.order_line.product_id = product
        self.assertFalse(self.wizard._match_po_line(mock))

    @needs_import_match
    def test_match_source_sections_and_notes_are_not_items(self):
        """A section or a note is not an item of the document.

        Review remark from Marcel: the item position counted every
        ``purchase.order.line``, so a section (or a note) dropped in the order
        consumed a position. In a "section + 2 products" order, nItemPed 1
        designated the section and nItemPed 2 the FIRST product: every
        position after the section pointed to the wrong line — and since the
        receipt side repeats the same count, the bill and the receipt agreed
        on the same wrong line instead of failing loudly.
        """
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._get_xml_product()
        order = self._create_confirmed_po(supplier, [product, product])

        # a section placed before the items, as users do in the interface
        self.env["purchase.order.line"].create(
            {
                "order_id": order.id,
                "display_type": "line_section",
                "name": "Granolas",
                "sequence": 1,
                "product_qty": 0.0,
                "product_uom_qty": 0.0,
            }
        )
        self.env.flush_all()
        items = order.order_line.filtered(lambda line: not line.display_type)
        self.assertEqual(len(items), 2)

        # the candidate view numbers the items, not the section
        candidates = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [
                ("source_type", "=", "po_line"),
                ("partner_id", "=", supplier.id),
                ("product_id", "=", product.id),
            ],
            order="po_line_no",
        )
        self.assertEqual(candidates.mapped("po_line_no"), [1, 2])

        # and nItemPed follows the same numbering: 2 is the second product
        self._prepare_wizard(self.xml_1)
        mock = MagicMock()
        mock.xPed = order.name
        mock.nItemPed = "2"
        self.assertEqual(self.wizard._match_po_line(mock), items[1])

        mock.nItemPed = "1"
        self.assertEqual(self.wizard._match_po_line(mock), items[0])

        # the reference synthesized on the bill keeps that numbering
        line = self.wizard.imported_products_ids[0]
        line.match_source_id = candidates[0]
        self.wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        _binding, edoc = self.wizard._import_edoc()
        self.assertEqual(
            edoc.fiscal_line_ids.filtered(
                lambda fline: fline.partner_order == order.name
            ).mapped("partner_order_line"),
            ["1"],
        )

    @needs_import_match
    def test_match_source_candidate_requires_open_quantity(self):
        """A receipt line with nothing left to receive is not proposed as a
        match source (the move is done, so it is no longer open)."""
        if self.env.get("stock.picking") is None:
            self.skipTest("stock module not installed")
        supplier = self._create_xml_issuer_supplier()
        company = self.env.ref("base.main_company")
        product = self._get_xml_product(is_storable=True)
        picking_type = self.env["stock.picking.type"].search(
            [("code", "=", "incoming"), ("company_id", "=", company.id)], limit=1
        )
        location_src = self.env.ref("stock.stock_location_suppliers")
        location_dest = picking_type.default_location_dest_id
        picking = self.env["stock.picking"].create(
            {
                "partner_id": supplier.id,
                "picking_type_id": picking_type.id,
                "location_id": location_src.id,
                "location_dest_id": location_dest.id,
                "move_ids": [
                    Command.create(
                        {
                            "name": product.name,
                            "product_id": product.id,
                            "product_uom_qty": 4.0,
                            "product_uom": product.uom_id.id,
                            "location_id": location_src.id,
                            "location_dest_id": location_dest.id,
                        }
                    )
                ],
            }
        )
        picking.action_confirm()
        picking.action_assign()
        candidates = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [
                ("source_type", "=", "stock_move"),
                ("partner_id", "=", supplier.id),
                ("product_id", "=", product.id),
            ]
        )
        self.assertEqual(len(candidates), 1, "the open move is proposed")

        # the warehouse prepared the full quantity and validated it: the move
        # is done, nothing left to receive, so it is no longer an open source
        picking.move_ids.quantity = 4.0
        self.env.flush_all()
        picking.button_validate()
        self.env.flush_all()
        candidates = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [
                ("source_type", "=", "stock_move"),
                ("partner_id", "=", supplier.id),
                ("product_id", "=", product.id),
            ]
        )
        self.assertFalse(candidates, "a fully prepared move must not be proposed")

    @needs_import_match
    def test_match_source_constraint_on_write(self):
        """The match source is validated server-side: another supplier's or
        another product's source cannot be written on the line."""
        if self.env.get("purchase.order") is None:
            self.skipTest("purchase module not installed")
        supplier = self._create_xml_issuer_supplier()
        product = self._get_xml_product()
        self._create_confirmed_po(supplier, [product])

        self._prepare_wizard(self.xml_1)
        line = self.wizard.imported_products_ids[0]
        self.assertTrue(line.match_source_id, "the single candidate is preselected")

        # a candidate of ANOTHER supplier
        other_supplier = self.env["res.partner"].create({"name": "Other Supplier"})
        self._create_confirmed_po(other_supplier, [product])
        self.env.flush_all()
        foreign = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [("partner_id", "=", other_supplier.id)], limit=1
        )
        self.assertTrue(foreign)
        with self.assertRaises(ValidationError):
            line.match_source_id = foreign

        # a candidate of the same supplier but ANOTHER product
        other_product = self.env["product.product"].create(
            {"name": "Another Candidate Product", "default_code": "CAND-OTHER"}
        )
        self._create_confirmed_po(supplier, [other_product])
        self.env.flush_all()
        wrong_product = self.env[
            "l10n_br_fiscal.document.import.match.candidate"
        ].search(
            [
                ("partner_id", "=", supplier.id),
                ("product_id", "=", other_product.id),
            ],
            limit=1,
        )
        self.assertTrue(wrong_product)
        with self.assertRaises(ValidationError):
            line.match_source_id = wrong_product

    def _xml_with_destination_cnpj(self, cnpj):
        return (
            self.xml_1.decode("utf-8")
            .replace("<CNPJ>81493979000189</CNPJ>", f"<CNPJ>{cnpj}</CNPJ>")
            .encode()
        )

    def test_destination_company_allowed_but_inactive_is_selected(self):
        """The destination CNPJ selects an allowed company even when it is not
        active in the company switcher: the import must not stay in the
        active company."""
        main_company = self.env.ref("base.main_company")
        dest_company = self.env["res.company"].create(
            {
                "name": "Destination Allowed Inactive",
                "vat": "11.222.333/0001-81",
                "currency_id": main_company.currency_id.id,
            }
        )
        self.env.user.write({"company_ids": [Command.link(dest_company.id)]})
        xml = self._xml_with_destination_cnpj("11222333000181")
        wizard = (
            self.env["l10n_br_fiscal.document.import.wizard"]
            .with_context(allowed_company_ids=[main_company.id])
            .create(
                {
                    "company_id": main_company.id,
                    "file": base64.b64encode(xml),
                }
            )
        )
        wizard._onchange_file()
        self.assertEqual(wizard.company_id, dest_company)
        self.assertTrue(wizard.imported_products_ids)
        self.assertEqual(wizard.imported_products_ids.company_id, dest_company)

    def test_destination_cnpj_of_two_companies_stops_the_import(self):
        """Two of our companies sharing the destination CNPJ: refuse to guess."""
        main_company = self.env.ref("base.main_company")
        self.env["ir.config_parameter"].sudo().set_param(
            "l10n_br_base.allow_cnpj_multi_ie", True
        )
        for name in ("Duplicate Destination One", "Duplicate Destination Two"):
            self.env["res.company"].create(
                {
                    "name": name,
                    "vat": "11.222.333/0001-81",
                    "currency_id": main_company.currency_id.id,
                }
            )
        xml = self._xml_with_destination_cnpj("11222333000181")
        with self.assertRaises(UserError):
            self._prepare_wizard(xml)

    def test_destination_company_not_allowed_stops_the_import(self):
        """A document addressed to a company the user has no access to must
        not be imported silently in the active company."""
        main_company = self.env.ref("base.main_company")
        self.env["res.company"].create(
            {
                "name": "Destination Not Allowed",
                "vat": "11.222.333/0001-81",
                "currency_id": main_company.currency_id.id,
            }
        )
        user = self.env["res.users"].create(
            {
                "name": "Importer Not Allowed",
                "login": "importer_not_allowed_company",
                "company_id": main_company.id,
                "company_ids": [Command.set([main_company.id])],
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
        xml = self._xml_with_destination_cnpj("11222333000181")
        wizard = (
            self.env["l10n_br_fiscal.document.import.wizard"]
            .with_user(user)
            .create(
                {
                    "company_id": main_company.id,
                    "file": base64.b64encode(xml),
                }
            )
        )
        with self.assertRaises(UserError):
            wizard._onchange_file()

    @needs_import_match
    def test_reimport_does_not_rewrite_the_origin_of_an_existing_document(self):
        """Re-importing a known access key must not overwrite the origin
        reference of an existing fiscal document."""
        supplier = self._create_xml_issuer_supplier()
        product = self._get_xml_product()
        self._create_confirmed_po(supplier, [product, product])
        self.env.flush_all()
        sources = self.env["l10n_br_fiscal.document.import.match.candidate"].search(
            [
                ("source_type", "=", "po_line"),
                ("partner_id", "=", supplier.id),
                ("product_id", "=", product.id),
            ],
            order="line_no",
        )
        self.assertEqual(len(sources), 2)

        self._prepare_wizard(self.xml_1)
        self.wizard.imported_products_ids.match_source_id = sources[0]
        self.wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        _binding, edoc = self.wizard._import_edoc()
        self.assertEqual(edoc.fiscal_line_ids.partner_order_line, "1")

        # same XML again, the operator picks the other order line
        self._prepare_wizard(self.xml_1)
        self.assertEqual(self.wizard.document_id, edoc)
        self.wizard.imported_products_ids.match_source_id = sources[1]
        self.wizard.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        with self.assertRaises(UserError):
            self.wizard._import_edoc()
        self.assertEqual(edoc.fiscal_line_ids.partner_order_line, "1")

    def test_find_fiscal_operation_compares_the_operation_direction(self):
        """The lookup compares the in/out direction of the operation (its
        ``fiscal_operation_type``), not its ``fiscal_type`` (purchase, sale,
        return…): it used to compare "in" with those values and hence never
        found anything."""
        self._prepare_wizard(self.xml_1)

        # 5102 is the CFOP the supplier declares on the XML; its counterpart
        # for the buyer (1102) is the one wired to the inbound "Compras"
        # operation. A CFOP that is already inbound (2xxx) has no counterpart
        # to look for, hence nothing to find.
        self.assertFalse(self.wizard._find_fiscal_operation("2102", "Compras", "in"))
        operation = self.wizard._find_fiscal_operation("5102", "Compras", "in")
        self.assertTrue(operation)
        self.assertEqual(operation.name, "Compras")
        self.assertEqual(operation.fiscal_operation_type, "in")
        # the direction is part of the lookup: it is compared with the
        # direction of the operation, not with its fiscal_type ("purchase")
        self.assertEqual(operation.fiscal_type, "purchase")
        outbound = self.wizard._find_fiscal_operation("5102", "Compras", "out")
        self.assertTrue(outbound)
        self.assertEqual(outbound.fiscal_operation_type, "out")
        self.assertNotEqual(outbound, operation)
