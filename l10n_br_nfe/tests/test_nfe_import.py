# Copyright 2021 - TODAY Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import importlib.resources
import json
import re

import nfelib
from nfelib.nfe.bindings.v4_0.leiaute_nfe_v4_00 import TnfeProc

from odoo.exceptions import UserError
from odoo.models import NewId
from odoo.tests import TransactionCase

from odoo.addons.l10n_br_fiscal.models.res_company import (
    DEFAULT_FISCAL_IMPORT_POLICY,
)


class NFeImportTest(TransactionCase):
    def test_import_in_nfe_dry_run(self):
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )

        binding = TnfeProc.from_xml(
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=True)
        )
        assert isinstance(nfe.id, NewId)
        self._check_nfe(nfe)

    def test_import_in_nfe(self):
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )
        binding = TnfeProc.from_xml(
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=False)
        )

        assert isinstance(nfe.id, int)
        self._check_nfe(nfe)

    def test_import_nfe_autxml_dedup(self):
        """autXML "contato" partners are deduplicated by CNPJ.

        An inbound NFe carrying the same CNPJ in both ``<autXML>`` and
        ``<infRespTec>`` (typical: the software house is both the authorized
        XML downloader and the technical responsible) must import a single
        partner instead of raising the l10n_br_base CNPJ uniqueness
        constraint.

        Regression test: the ``_build_attr`` autXML shortcut MUST return
        after setting the deduplicated ``Command.set`` values, otherwise the
        generic o2m path overwrites them with ``Command.create`` entries and
        the same partners are created a second time at document create (a
        merge resolution once dropped that return and broke supplier NFe
        imports carrying an autXML section).
        """
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )
        xml = (
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )

        # the sample has <infRespTec> with Akretion's CNPJ; use the same
        # fresh CNPJ for both <infRespTec> and a new <autXML> entry
        cnpj = "12345678000195"
        assert "<autXML>" not in xml
        xml = xml.replace("<CNPJ>11034414000158</CNPJ>", f"<CNPJ>{cnpj}</CNPJ>")
        xml = xml.replace("</infNFe>", f"<autXML><CNPJ>{cnpj}</CNPJ></autXML></infNFe>")
        binding = TnfeProc.from_xml(xml)

        before = self.env["res.partner"].search_count(
            [("cnpj_cpf_stripped", "=", cnpj)]
        )
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=False)
        )
        after = self.env["res.partner"].search_count([("cnpj_cpf_stripped", "=", cnpj)])

        # exactly one "contato" partner for the autXML/infRespTec CNPJ
        self.assertEqual(after - before, 1)
        self.assertEqual(len(nfe.nfe40_autXML), 1)

    def test_items_without_gtin_do_not_all_match_the_same_product(self):
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )
        xml = (
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )
        xml = re.sub(r"<cEAN>[^<]*</cEAN>", "<cEAN>SEM GTIN</cEAN>", xml)
        xml = re.sub(
            r"<cEANTrib>[^<]*</cEANTrib>", "<cEANTrib>SEM GTIN</cEANTrib>", xml
        )

        binding = TnfeProc.from_xml(xml)
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=False)
        )

        codes = [line.nfe40_cProd for line in nfe.fiscal_line_ids]
        self.assertEqual(len(set(codes)), len(codes))
        self.assertEqual(
            [line.product_id.default_code for line in nfe.fiscal_line_ids], codes
        )
        products = nfe.fiscal_line_ids.mapped("product_id")
        self.assertEqual(len(products), len(nfe.fiscal_line_ids))

    def _check_nfe(self, nfe):
        self.assertEqual(type(nfe)._name, "l10n_br_fiscal.document")
        self.assertEqual(
            nfe.document_type_id, self.env.ref("l10n_br_fiscal.document_55")
        )
        self.assertEqual(nfe.document_number, "47428")

        # here we check that emit and enderEmit
        # are now the supplier data (partner_id)
        self.assertEqual(nfe.partner_id.name, "Alimentos Saudaveis")
        # (CNPJ is not formated yet in dry run)
        self.assertTrue(
            nfe.partner_id.cnpj_cpf in ("34.128.745/0001-52", "34128745000152")
        )
        # this tests the _extract_related_values method for related values:
        self.assertEqual(nfe.partner_id.legal_name, "Alimentos Ltda.")

        # enderDest
        nfe.partner_id._inverse_nfe40_CEP()
        self.assertEqual(nfe.partner_id.street_name, "Rua Fonseca")  # related xLgr
        self.assertEqual(nfe.partner_id.zip, "13877-123")
        self.assertEqual(nfe.partner_id.nfe40_CEP, "13877123")
        self.assertEqual(nfe.partner_id.city_id.name, "São João da Boa Vista")

        # now we check that company_id is unchanged
        self.assertEqual(nfe.company_id, self.env.ref("base.main_company"))

        # this tests that value is not overrident by stacked default vals
        self.assertEqual(nfe.nfe40_modFrete, "0")  # (default is 9)

        # lines data
        self.assertEqual(len(nfe.fiscal_line_ids), 6)
        self.assertEqual(nfe.fiscal_line_ids[0].quantity, 6)
        # NOTE / FIXME price unit is rounded to 7.16 if create and 7.155 if dry run
        self.assertTrue(abs(nfe.fiscal_line_ids[0].price_unit - 7.16) < 0.01)
        self.assertTrue(abs(nfe.fiscal_line_ids[0].fiscal_price - 7.16) < 0.01)

        # impostos
        self.assertEqual(nfe.fiscal_line_ids[0].icms_base_type, "0")
        self.assertEqual(nfe.fiscal_line_ids[0].icms_cst_id.code, "00")
        self.assertEqual(nfe.fiscal_line_ids[0].icms_base, 50.60)
        self.assertEqual(nfe.fiscal_line_ids[0].icms_value, 6.07)
        self.assertEqual(nfe.fiscal_line_ids[0].ipi_value, 0)

        # products
        self.assertEqual(nfe.fiscal_line_ids[0].nfe40_nItem, "1")
        self.assertEqual(nfe.fiscal_line_ids[0].product_id.name, "QUINOA 100G (2X50G)")
        self.assertEqual(nfe.fiscal_line_ids[0].product_id.barcode, "7897846902086")
        self.assertEqual(
            nfe.fiscal_line_ids[0].product_id.ncm_id.name[0:14], "Trigo mourisco"
        )
        self.assertEqual(nfe.fiscal_line_ids[0].product_id.ncm_id.code, "1008.50.90")

        self.assertEqual(
            nfe.fiscal_line_ids[1].product_id.name, "QUINOA VEGETAIS 100G (2X50G)"
        )
        self.assertEqual(
            nfe.fiscal_line_ids[2].product_id.name, "QUINOA PICANTE 100G (2X50G)"
        )

    def test_import_in_nfe_delivery_address(self):
        """A purchase NFe with an <entrega> block must import the delivery
        address into the stored partner_shipping_id (nfe40_entrega is a
        non-stored computed field, so it cannot hold the imported value)."""
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )
        xml = (
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )
        entrega = (
            "<entrega>"
            "<CNPJ>34128745000152</CNPJ>"
            "<xLgr>Rua da Entrega</xLgr><nro>999</nro><xBairro>Centro</xBairro>"
            "<cMun>3550308</cMun><xMun>SAO PAULO</xMun><UF>SP</UF>"
            "<CEP>01001000</CEP><cPais>1058</cPais><xPais>Brasil</xPais>"
            "</entrega>"
        )
        xml = xml.replace("</dest>", "</dest>" + entrega, 1)
        binding = TnfeProc.from_xml(xml)
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=False)
        )
        shipping = nfe.partner_shipping_id
        self.assertTrue(shipping, "delivery address was not imported")
        self.assertNotEqual(shipping, nfe.partner_id)
        self.assertEqual(shipping.type, "delivery")
        self.assertEqual(shipping.street_name, "Rua da Entrega")
        self.assertEqual(shipping.zip, "01001-000")

    def test_import_in_nfe_creates_reduced_tax(self):
        """A purchase NFe line declaring an ICMS base reduction (CST 20 with
        pRedBC) for which the company has no matching fiscal tax must create a
        tax carrying that percent_reduction, instead of falling back to a
        plain no-reduction tax (which would compute a wrong ICMS credit)."""
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )
        xml = (
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )
        # Replace the first ICMS00 node with an ICMS20 (base reduction).
        # pICMS 7.00 + 33.33% reduction is unlikely to pre-exist -> forces
        # the create-if-not-found branch.
        icms20 = (
            "<ICMS20>"
            "<orig>0</orig><CST>20</CST><modBC>3</modBC>"
            "<pRedBC>33.33</pRedBC><vBC>33.73</vBC>"
            "<pICMS>7.00</pICMS><vICMS>2.36</vICMS>"
            "</ICMS20>"
        )
        xml = re.sub(r"<ICMS00>.*?</ICMS00>", icms20, xml, count=1, flags=re.S)

        existing = self.env["l10n_br_fiscal.tax"].search(
            [
                ("tax_group_id", "=", self.env.ref("l10n_br_fiscal.tax_group_icms").id),
                ("percent_amount", "=", 7.0),
                ("percent_reduction", "=", 33.33),
            ]
        )
        self.assertFalse(existing, "test precondition: reduced tax must not exist")

        binding = TnfeProc.from_xml(xml)
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=False)
        )
        created = self.env["l10n_br_fiscal.tax"].search(
            [
                ("tax_group_id", "=", self.env.ref("l10n_br_fiscal.tax_group_icms").id),
                ("percent_amount", "=", 7.0),
                ("percent_reduction", "=", 33.33),
            ]
        )
        self.assertTrue(created, "reduced ICMS tax was not created on import")
        line = nfe.fiscal_line_ids[0]
        self.assertEqual(line.icms_tax_id, created)
        self.assertEqual(line.icms_tax_id.percent_reduction, 33.33)

    def test_import_in_nfe_product_creation_forbidden(self):
        """Unmapped product raises when the import policy forbids creating it."""
        policy = dict(DEFAULT_FISCAL_IMPORT_POLICY)
        policy["product.product"] = "raise"
        self.env.company.fiscal_import_policy = json.dumps(policy)
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )
        binding = TnfeProc.from_xml(
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )

        # The sample NFe has a product code that won't match any existing
        # product in this fresh test DB (the post_init_hook demo import only
        # runs with demo data). With 'product.product': 'raise' the import must
        # raise a UserError instead of silently creating a partial product.
        with self.assertRaises(UserError) as ctx:
            self.env["l10n_br_fiscal.document"].import_binding_nfe(
                binding, edoc_type="in", dry_run=False
            )

        message = str(ctx.exception)
        # The model description (Product Variant) is mentioned
        self.assertIn("Product Variant", message)
        # The search keys used are described
        self.assertIn("Searched using:", message)
        # The XML values that failed to match are echoed
        self.assertIn("XML values received:", message)

    def test_import_in_nfe_product_placeholder_by_default(self):
        """Unmapped product is linked to the placeholder under the default
        policy, so the document imports instead of raising."""
        self.env.company.fiscal_import_policy = json.dumps(DEFAULT_FISCAL_IMPORT_POLICY)
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )
        binding = TnfeProc.from_xml(
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )

        document = self.env["l10n_br_fiscal.document"].import_binding_nfe(
            binding, edoc_type="in", dry_run=False
        )
        placeholder = self.env["product.product"]._spec_import_placeholder_id()
        self.assertTrue(placeholder)
        self.assertIn(placeholder, document.fiscal_line_ids.product_id.ids)

    def test_import_out_nfe(self):
        "(can be useful after an ERP migration)"

    def test_import_in_nfe_ipi_reaches_the_totals(self):
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )
        xml = (
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )
        ipi = (
            "<IPI><cEnq>999</cEnq><IPITrib>"
            "<CST>50</CST><vBC>50.60</vBC><pIPI>6.50</pIPI><vIPI>3.29</vIPI>"
            "</IPITrib></IPI>"
        )
        xml = re.sub(r"<IPI>.*?</IPI>", ipi, xml, count=1, flags=re.S)

        binding = TnfeProc.from_xml(xml)
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=False)
        )
        line = nfe.fiscal_line_ids[0]
        self.assertAlmostEqual(line.ipi_value, 3.29, places=2)
        self.assertAlmostEqual(line.amount_tax_not_included, 3.29, places=2)
        self.assertAlmostEqual(line.fiscal_amount_tax, 3.29, places=2)
        self.assertAlmostEqual(line.amount_tax_included, 7.64, places=2)

    def _sample_nfe_xml(self):
        res_items = (
            "nfe",
            "samples",
            "v4_0",
            "leiauteNFe",
            "35180834128745000152550010000474281920007498-nfe.xml",
        )
        return (
            importlib.resources.files(nfelib.__name__)
            .joinpath(*res_items)
            .read_bytes()
            .decode()
        )

    def test_import_out_nfe_foreign_recipient(self):
        """An outbound NFe to a foreign recipient (export) identifies the
        recipient only by idEstrangeiro: the import must not require a
        CNPJ/CPF (it used to fail with an unbound dest_vat)."""
        foreign_dest = (
            "<dest>"
            "<idEstrangeiro>US123456789</idEstrangeiro>"
            "<xNome>FOREIGN AVIATION BUYER INC</xNome>"
            "<enderDest>"
            "<xLgr>MAIN STREET</xLgr><nro>100</nro><xBairro>DOWNTOWN</xBairro>"
            "<cMun>9999999</cMun><xMun>EXTERIOR</xMun><UF>EX</UF>"
            "<cPais>2496</cPais><xPais>ESTADOS UNIDOS</xPais>"
            "</enderDest>"
            "<indIEDest>9</indIEDest>"
            "</dest>"
        )
        xml = re.sub(
            r"<dest>.*?</dest>",
            foreign_dest,
            self._sample_nfe_xml(),
            count=1,
            flags=re.S,
        )
        binding = TnfeProc.from_xml(xml)
        nfe = self.env["l10n_br_fiscal.document"].import_binding_nfe(
            binding, edoc_type="out", dry_run=False
        )
        self.assertEqual(nfe.partner_id.name, "FOREIGN AVIATION BUYER INC")
        self.assertFalse(nfe.partner_id.vat)

    def test_import_in_nfe_reduced_tax_other_cst(self):
        """The reduced ICMS tax created on import is looked up by rate,
        reduction AND CST, so its name must carry the CST: when a tax with
        the same rate and reduction already exists for another CST, the new
        one must not clash on the unique tax name."""
        icms_group = self.env.ref("l10n_br_fiscal.tax_group_icms")
        cst_70 = self.env["l10n_br_fiscal.cst"].search(
            [("code", "=", "70"), ("tax_domain", "=", "icms")], limit=1
        )
        self.env["l10n_br_fiscal.tax"].create(
            {
                "name": "ICMS 7.0% Com Red. 33.33%",
                "tax_group_id": icms_group.id,
                "percent_amount": 7.0,
                "percent_reduction": 33.33,
                "percent_debit_credit": 0,
                "value_amount": 0,
                "icmsst_mva_percent": 0,
                "icmsst_value": 0,
                "cst_in_id": cst_70.id,
                "cst_out_id": cst_70.id,
            }
        )
        icms20 = (
            "<ICMS20>"
            "<orig>0</orig><CST>20</CST><modBC>3</modBC>"
            "<pRedBC>33.33</pRedBC><vBC>33.73</vBC>"
            "<pICMS>7.00</pICMS><vICMS>2.36</vICMS>"
            "</ICMS20>"
        )
        xml = re.sub(
            r"<ICMS00>.*?</ICMS00>", icms20, self._sample_nfe_xml(), count=1, flags=re.S
        )
        binding = TnfeProc.from_xml(xml)
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=False)
        )
        tax = nfe.fiscal_line_ids[0].icms_tax_id
        self.assertEqual(tax.percent_reduction, 33.33)
        self.assertEqual(tax.cst_in_id.code, "20")
        self.assertEqual(tax.name, "ICMS 7.0% Com Red. 33.33% CST 20")

    def test_import_in_nfe_reports_unlinked_tax(self):
        """A declared tax whose CST/rate matches no fiscal tax must be
        reported in the chatter import summary (item, rate, value) instead of
        staying silently unlinked."""
        pis_outr = (
            "<PIS><PISOutr>"
            "<CST>49</CST><vBC>50.60</vBC>"
            "<pPIS>2.3456</pPIS><vPIS>3.28</vPIS>"
            "</PISOutr></PIS>"
        )
        xml = re.sub(
            r"<PIS>.*?</PIS>", pis_outr, self._sample_nfe_xml(), count=1, flags=re.S
        )
        binding = TnfeProc.from_xml(xml)
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=False)
        )
        line = nfe.fiscal_line_ids[0]
        self.assertAlmostEqual(line.pis_value, 3.28, places=2)
        self.assertFalse(line.pis_tax_id)
        body = "\n".join(message.body or "" for message in nfe.message_ids)
        self.assertIn("Import summary", body)
        self.assertIn("item 1", body)
        self.assertIn("PIS not linked", body)
        self.assertIn("2.3456", body)
        self.assertIn("3.28", body)

    def test_import_in_nfe_reports_unknown_ncm_fallback(self):
        """An unknown declared NCM must be reported with the item and the code
        actually used (product NCM), not as a missing field left empty."""
        xml = self._sample_nfe_xml()
        self.assertIn("<NCM>10085090</NCM>", xml)
        xml = xml.replace("<NCM>10085090</NCM>", "<NCM>99999999</NCM>", 1)
        binding = TnfeProc.from_xml(xml)
        nfe = (
            self.env["l10n_br_fiscal.document"]
            .with_context(allow_product_creation=True)
            .import_binding_nfe(binding, edoc_type="in", dry_run=False)
        )
        line = nfe.fiscal_line_ids[0]
        self.assertTrue(line.product_id.ncm_id)
        self.assertEqual(line.ncm_id, line.product_id.ncm_id)
        body = "\n".join(message.body or "" for message in nfe.message_ids)
        self.assertIn("item 1", body)
        self.assertIn("99999999", body)
        self.assertIn(line.product_id.ncm_id.code, body)
        self.assertNotIn("Not created: l10n_br_fiscal.ncm", body)
