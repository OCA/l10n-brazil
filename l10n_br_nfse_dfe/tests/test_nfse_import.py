# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

from odoo.tests.common import TransactionCase

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    DOCUMENT_ISSUER_PARTNER,
    MODELO_FISCAL_NFSE,
)
from odoo.addons.l10n_br_nfse_dfe.services.nfse_xml import parse_nfse_xml
from odoo.addons.l10n_br_nfse_dfe.tests.test_nfse_dfe import (
    ACCESS_KEY,
    PROVIDER_CNPJ,
    nfse_xml,
)


class TestNfseImport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.provider = cls.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", PROVIDER_CNPJ)], limit=1
        )
        if not cls.provider:
            raise AssertionError("Demo provider CNPJ 59594315000157 was not found")
        service_model = cls.env["l10n_br_fiscal.service.type"]
        cls.service_type = service_model.search([("code", "=", "1.01.01")], limit=1)
        if not cls.service_type:
            cls.service_type = service_model.create(
                {
                    "code": "1.01.01",
                    "name": "Test national service",
                    "internal_type": "normal",
                }
            )
        nbs_model = cls.env["l10n_br_fiscal.nbs"]
        cls.nbs = nbs_model.search([("code_unmasked", "=", "123456789")], limit=1)
        if not cls.nbs:
            cls.nbs = nbs_model.create(
                {
                    "code": "123456789",
                    "name": "Test NBS",
                    "code_unmasked": "123456789",
                }
            )

    def _wizard(self, retention="1"):
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "file": base64.b64encode(nfse_xml(retention=retention)),
            }
        )
        wizard._onchange_file()
        return wizard

    def test_import_creates_inbound_service_document_once(self):
        wizard = self._wizard()
        self.assertEqual(wizard.document_type, MODELO_FISCAL_NFSE)
        self.assertEqual(wizard.document_key, ACCESS_KEY)
        self.assertEqual(wizard.partner_id, self.provider)
        service_line = self.env.ref("l10n_br_fiscal.fo_compras_servico")
        self.assertEqual(wizard.fiscal_operation_id, service_line.fiscal_operation_id)
        self.assertEqual(wizard.nfse_service_description, "Consulting")
        self.assertEqual(wizard.nfse_service_code, "010101")
        self.assertEqual(wizard.nfse_nbs_code, "123456789")
        _binding, document = wizard._create_edoc_from_file()
        self.assertEqual(document.document_type_id.code, MODELO_FISCAL_NFSE)
        self.assertEqual(document.issuer, DOCUMENT_ISSUER_PARTNER)
        self.assertTrue(document.imported_document)
        self.assertEqual(document.fiscal_operation_type, "in")
        self.assertEqual(document.document_key, ACCESS_KEY)
        self.assertEqual(document.document_serie, "00007")
        self.assertEqual(document.partner_id, self.provider)
        line = document.fiscal_line_ids
        self.assertEqual(len(line), 1)
        self.assertEqual(line.fiscal_operation_line_id, service_line)
        self.assertEqual(line.name, "Consulting")
        self.assertAlmostEqual(line.price_unit, 20.0)
        self.assertAlmostEqual(line.issqn_value, 0.4)
        self.assertEqual(line.issqn_tax_id, self.env.ref("l10n_br_fiscal.tax_issqn_2"))
        self.assertIn(line.issqn_tax_id, line.fiscal_tax_ids)
        self.assertFalse(line.issqn_wh_tax_id)
        self.assertEqual(line.issqn_fg_city_id.ibge_code, "3550308")
        self.assertEqual(line.service_type_id, self.service_type)
        self.assertEqual(line.nbs_id, self.nbs)
        self.assertAlmostEqual(line.issqn_wh_value, 0.0)

        again = self._wizard()
        self.assertEqual(again.document_id, document)
        before = self.env["l10n_br_fiscal.document"].search_count(
            [("document_key", "=", ACCESS_KEY)]
        )
        again._import_edoc()
        after = self.env["l10n_br_fiscal.document"].search_count(
            [("document_key", "=", ACCESS_KEY)]
        )
        self.assertEqual(before, after)

    def _extra_inbound_issqn_line(self):
        operation = self.env["l10n_br_fiscal.operation"].create(
            {
                "code": "CPS-TEST",
                "name": "Service purchase test",
                "fiscal_operation_type": "in",
                "fiscal_type": "purchase",
                "state": "approved",
            }
        )
        return self.env["l10n_br_fiscal.operation.line"].create(
            {
                "name": "Extra service purchase",
                "fiscal_operation_id": operation.id,
                "tax_icms_or_issqn": "issqn",
                "state": "approved",
            }
        )

    def test_two_inbound_issqn_lines_leave_the_operation_empty(self):
        self._extra_inbound_issqn_line()
        wizard = self._wizard()
        self.assertFalse(wizard.fiscal_operation_id)

    def test_no_inbound_issqn_line_leaves_the_operation_empty(self):
        service_line = self.env.ref("l10n_br_fiscal.fo_compras_servico")
        service_line.tax_icms_or_issqn = False
        wizard = self._wizard()
        self.assertFalse(wizard.fiscal_operation_id)

    def test_company_operation_is_used_on_import(self):
        other_line = self._extra_inbound_issqn_line()
        self.company.nfse_import_fiscal_operation_id = other_line.fiscal_operation_id
        wizard = self._wizard()
        self.assertEqual(wizard.fiscal_operation_id, other_line.fiscal_operation_id)
        _binding, document = wizard._create_edoc_from_file()
        self.assertEqual(document.fiscal_operation_id, other_line.fiscal_operation_id)
        self.assertEqual(document.fiscal_line_ids.fiscal_operation_line_id, other_line)

    def test_an_empty_company_operation_keeps_the_issqn_line_search(self):
        self.assertFalse(self.company.nfse_import_fiscal_operation_id)
        service_line = self.env.ref("l10n_br_fiscal.fo_compras_servico")
        wizard = self._wizard()
        self.assertEqual(wizard.fiscal_operation_id, service_line.fiscal_operation_id)

    def test_a_changed_operation_keeps_the_users_choice(self):
        service_line = self.env.ref("l10n_br_fiscal.fo_compras_servico")
        other_line = self._extra_inbound_issqn_line()
        wizard = self._wizard()
        self.assertFalse(wizard.fiscal_operation_id)
        wizard.fiscal_operation_id = service_line.fiscal_operation_id
        _binding, document = wizard._create_edoc_from_file()
        self.assertEqual(document.fiscal_operation_id, service_line.fiscal_operation_id)
        self.assertNotEqual(
            document.fiscal_line_ids.fiscal_operation_line_id, other_line
        )

    def test_retention_codes_two_and_three_withhold_issqn(self):
        withheld = parse_nfse_xml(nfse_xml(retention="2"))
        self.assertEqual(withheld["provider_cnpj"], PROVIDER_CNPJ)
        self.assertEqual(withheld["issqn_wh_value"], 0.4)
        not_withheld = parse_nfse_xml(nfse_xml(retention="1"))
        self.assertEqual(not_withheld["issqn_wh_value"], 0.0)
        wizard = self._wizard(retention="2")
        _binding, document = wizard._create_edoc_from_file()
        line = document.fiscal_line_ids
        self.assertEqual(line.issqn_tax_id, self.env.ref("l10n_br_fiscal.tax_issqn_2"))
        self.assertEqual(
            line.issqn_wh_tax_id, self.env.ref("l10n_br_fiscal.tax_issqn_wh_2")
        )
        self.assertIn(line.issqn_wh_tax_id, line.fiscal_tax_ids)

    def test_import_keeps_ibs_cbs_and_federal_withholdings(self):
        parsed = parse_nfse_xml(_reform_nfse_xml())
        self.assertEqual(parsed["ibs_base"], 3575.44)
        self.assertEqual(parsed["ibs_percent"], 0.10)
        self.assertEqual(parsed["ibs_reduction"], 30.0)
        self.assertEqual(parsed["ibs_value"], 2.50)
        self.assertEqual(parsed["cbs_percent"], 0.90)
        self.assertEqual(parsed["cbs_reduction"], 30.0)
        self.assertEqual(parsed["cbs_value"], 22.53)
        self.assertEqual(parsed["ibs_cbs_cst"], "200")
        self.assertEqual(parsed["tax_classification_code"], "200052")
        self.assertEqual(parsed["pis_value"], 25.44)
        self.assertEqual(parsed["cofins_value"], 117.42)
        self.assertTrue(parsed["pis_withheld"])
        self.assertTrue(parsed["cofins_withheld"])
        self.assertEqual(parsed["irpj_wh_value"], 58.71)
        self.assertEqual(parsed["csll_wh_value"], 39.14)
        self.assertEqual(parsed["issqn_wh_value"], 0.0)
        self.assertEqual(parsed["issqn_city_ibge"], "3205200")

        # the issuer still used the rate already replaced
        classification = self.env.ref("l10n_br_fiscal.tax_classification_200052")
        classification.tax_cbs_id.replaced_on = "2020-01-01"
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "file": base64.b64encode(_reform_nfse_xml()),
            }
        )
        wizard._onchange_file()
        _binding, document = wizard._create_edoc_from_file()
        line = document.fiscal_line_ids
        self.assertAlmostEqual(line.price_unit, 3914.0)
        self.assertAlmostEqual(line.issqn_value, 195.70)
        self.assertEqual(line.issqn_tax_id, self.env.ref("l10n_br_fiscal.tax_issqn_5"))
        self.assertIn(line.issqn_tax_id, line.fiscal_tax_ids)
        self.assertFalse(line.issqn_wh_tax_id)
        self.assertEqual(line.issqn_fg_city_id.ibge_code, "3205200")
        self.assertAlmostEqual(line.ibs_base, 3575.44)
        self.assertAlmostEqual(line.ibs_percent, 0.10)
        self.assertAlmostEqual(line.ibs_reduction, 30.0)
        self.assertAlmostEqual(line.ibs_value, 2.50)
        self.assertAlmostEqual(line.cbs_percent, 0.90)
        self.assertAlmostEqual(line.cbs_reduction, 30.0)
        self.assertAlmostEqual(line.cbs_value, 22.53)
        self.assertEqual(line.ibs_cst_id.code, "200")
        self.assertEqual(line.cbs_cst_id.code, "200")
        self.assertEqual(line.tax_classification_id.code, "200052")
        self.assertEqual(line.ibs_tax_id, line.tax_classification_id.tax_ibs_id)
        self.assertEqual(line.cbs_tax_id, line.tax_classification_id.tax_cbs_id)
        self.assertAlmostEqual(line.pis_value, 25.44)
        self.assertAlmostEqual(line.pis_wh_value, 25.44)
        self.assertAlmostEqual(line.cofins_value, 117.42)
        self.assertAlmostEqual(line.cofins_wh_value, 117.42)
        self.assertEqual(line.pis_cst_id.code, "01")
        self.assertEqual(line.cofins_cst_id.code, "01")
        self.assertEqual(
            line.pis_wh_tax_id, self.env.ref("l10n_br_fiscal.tax_pis_wh_0_65")
        )
        self.assertEqual(
            line.cofins_wh_tax_id, self.env.ref("l10n_br_fiscal.tax_cofins_wh_3")
        )
        self.assertIn(line.pis_wh_tax_id, line.fiscal_tax_ids)
        self.assertIn(line.cofins_wh_tax_id, line.fiscal_tax_ids)
        self.assertAlmostEqual(line.irpj_wh_value, 58.71)
        self.assertAlmostEqual(line.irpj_wh_percent, 1.5)
        self.assertAlmostEqual(line.csll_wh_value, 39.14)
        self.assertIn(line.ibs_tax_id, line.fiscal_tax_ids)
        self.assertIn(line.cbs_tax_id, line.fiscal_tax_ids)
        self.assertIn(line.pis_tax_id, line.fiscal_tax_ids)
        self.assertIn(line.cofins_tax_id, line.fiscal_tax_ids)

    def test_import_reads_the_nt009_ibs_cbs_classification(self):
        """NT 009 moved CST and cClassTrib out of the gIBSCBS group."""
        parsed = parse_nfse_xml(_reform_nfse_xml(nt009_layout=True))
        self.assertEqual(parsed["ibs_cbs_cst"], "200")
        self.assertEqual(parsed["tax_classification_code"], "200052")
        self.assertEqual(parsed["ibs_value"], 2.50)
        self.assertEqual(parsed["cbs_value"], 22.53)
        self.assertEqual(parsed["pis_value"], 25.44)

    def test_import_creates_unknown_provider(self):
        cnpj = "12345678000195"
        self.assertFalse(
            self.env["res.partner"].search([("cnpj_cpf_stripped", "=", cnpj)], limit=1)
        )
        key = "1" * 50
        xml = f"""<?xml version="1.0" encoding="UTF-8"?>
<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse">
  <infNFSe Id="NFS{key}">
    <nNFSe>9</nNFSe>
    <dhProc>2023-09-09T12:42:06-03:00</dhProc>
    <cLocIncid>3550308</cLocIncid>
    <emit>
      <CNPJ>{cnpj}</CNPJ>
      <xNome>Created Provider LTDA</xNome>
      <xFant>Created Provider</xFant>
    </emit>
    <valores><vLiq>20.00</vLiq></valores>
    <DPS><infDPS>
      <serie>1</serie><nDPS>9</nDPS>
      <prest>
        <CNPJ>{cnpj}</CNPJ>
        <IM>12345</IM>
        <fone>1133334444</fone>
        <email>provider@example.com</email>
        <end>
          <endNac><cMun>3550308</cMun><CEP>01310100</CEP></endNac>
          <xLgr>Paulista</xLgr>
          <nro>1000</nro>
          <xBairro>Bela Vista</xBairro>
        </end>
      </prest>
      <serv><cServ><xDescServ>Consulting</xDescServ></cServ></serv>
      <valores><vServPrest><vServ>20.00</vServ></vServPrest></valores>
    </infDPS></DPS>
  </infNFSe>
</NFSe>
""".encode()
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": self.company.id, "file": base64.b64encode(xml)}
        )
        wizard._onchange_file()
        self.assertFalse(wizard.partner_id)
        self.assertFalse(
            self.env["res.partner"].search([("cnpj_cpf_stripped", "=", cnpj)], limit=1)
        )
        _binding, document = wizard._create_edoc_from_file()
        partner = self.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", cnpj)], limit=1
        )
        self.assertEqual(document.partner_id, partner)
        self.assertEqual(partner.legal_name, "Created Provider LTDA")
        self.assertEqual(partner.name, "Created Provider")
        self.assertEqual(partner.cnpj_cpf_stripped, cnpj)
        self.assertTrue(partner.is_company)
        self.assertEqual(partner.l10n_br_im_code, "12345")
        self.assertEqual(partner.street_name, "Paulista")
        self.assertEqual(partner.street_number, "1000")
        self.assertEqual(partner.district, "Bela Vista")
        self.assertEqual(partner.zip, "01310100")
        self.assertEqual(partner.city_id.ibge_code, "3550308")
        self.assertEqual(partner.country_id.code, "BR")
        self.assertEqual(partner.phone, "1133334444")
        self.assertEqual(partner.email, "provider@example.com")

    def _rich_wizard(self, **values):
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "file": base64.b64encode(_rich_nfse_xml()),
                **values,
            }
        )
        wizard._onchange_file()
        return wizard

    def test_preview_shows_the_xml_taker_without_blocking(self):
        wizard = self._rich_wizard()
        self.assertEqual(wizard.destination_cnpj, "33.445.566/0001-86")
        self.assertEqual(wizard.destination_name, "Taker Construcoes LTDA")
        self.assertNotEqual(wizard.destination_partner_id, self.company.partner_id)
        _binding, document = wizard._create_edoc_from_file()
        self.assertTrue(document)

    def test_import_maps_identification_and_classification(self):
        indicator = self.env["l10n_br_fiscal.operation.indicator"].search(
            [("code", "=", "020101")], limit=1
        )
        self.assertTrue(indicator, "Operation indicator 020101 must be loaded")
        taxation_code = self.env["l10n_br_fiscal.national.taxation.code"].create(
            {"code": "070202", "name": "Test national taxation code"}
        )
        product = self.env["product.product"].create(
            {"name": "Manually chosen service", "type": "service"}
        )
        wizard = self._rich_wizard()
        self.assertFalse(wizard.partner_id, "The provider must be created")
        wizard.product_id = product
        _binding, document = wizard._create_edoc_from_file()
        self.assertEqual(document.nfse_environment, "1")
        self.assertEqual(document.ind_final, "1")
        self.assertEqual(document.civil_construction_code, "CNO-9876")
        self.assertTrue(document.original_xml_file_id)
        self.assertEqual(document.original_xml_file_id.res_id, document.id)
        line = document.fiscal_line_ids
        self.assertEqual(line.product_id, product)
        self.assertEqual(line.name, "Preliminary renovation services")
        self.assertEqual(line.operation_indicator_id, indicator)
        self.assertEqual(line.national_taxation_code_id, taxation_code)
        self.assertEqual(document.partner_id.tax_framework, "1")
        self.assertTrue(document.partner_id.fiscal_profile_id.is_company)
        self.assertEqual(document.partner_id.fiscal_profile_id.tax_framework, "1")
        # No state registration in the NFS-e: never a contributor of ICMS.
        self.assertEqual(document.partner_id.ind_ie_dest, "9")

    def test_auto_created_product_gets_the_operation_indicator(self):
        indicator = self.env["l10n_br_fiscal.operation.indicator"].search(
            [("code", "=", "020101")], limit=1
        )
        wizard = self._rich_wizard(allow_product_creation=True)
        self.assertFalse(wizard.product_id)
        _binding, document = wizard._create_edoc_from_file()
        line = document.fiscal_line_ids
        product = line.product_id
        self.assertEqual(product.name, "Preliminary renovation services")
        self.assertEqual(product.operation_indicator_id, indicator)
        self.assertEqual(line.uom_id, product.uom_po_id)
        self.assertFalse(self.company.nfse_import_product_id)

    def test_without_creation_no_product_is_created(self):
        products_before = self.env["product.product"].search_count([])
        wizard = self._rich_wizard()
        self.assertFalse(wizard.allow_product_creation)
        self.assertFalse(wizard.product_id)
        _binding, document = wizard._create_edoc_from_file()
        self.assertFalse(document.fiscal_line_ids.product_id)
        self.assertEqual(self.env["product.product"].search_count([]), products_before)

    def test_default_import_product_fills_the_wizard(self):
        product = self.env["product.product"].create(
            {"name": "Imported NFS-e service", "type": "service"}
        )
        self.company.nfse_import_product_id = product
        wizard = self._wizard()
        self.assertEqual(wizard.product_id, product)
        _binding, document = wizard._create_edoc_from_file()
        self.assertEqual(document.fiscal_line_ids.product_id, product)


def _rich_nfse_xml():
    """National NFS-e shaped like a real inbound construction note.

    The taker is not the importing company, the note is from production,
    the provider is a new ME/EPP and the DPS carries cIndOp, indFinal and
    the construction code.
    """
    key = "4" * 50
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse">
  <infNFSe Id="NFS{key}">
    <nNFSe>24</nNFSe>
    <cLocIncid>3205309</cLocIncid>
    <dhProc>2026-11-26T16:55:59-03:00</dhProc>
    <emit>
      <CNPJ>11222333000181</CNPJ>
      <xNome>Rich Provider Construcoes LTDA</xNome>
    </emit>
    <valores>
      <vBC>20970.00</vBC>
      <pAliqAplic>5.00</pAliqAplic>
      <vISSQN>1048.50</vISSQN>
      <vLiq>20970.00</vLiq>
    </valores>
    <DPS>
      <infDPS>
        <tpAmb>1</tpAmb>
        <dhEmi>2026-11-26T16:55:59-03:00</dhEmi>
        <serie>70000</serie>
        <nDPS>59</nDPS>
        <prest>
          <CNPJ>11222333000181</CNPJ>
          <regTrib><opSimpNac>3</opSimpNac><regEspTrib>0</regEspTrib></regTrib>
        </prest>
        <toma>
          <CNPJ>33445566000186</CNPJ>
          <xNome>Taker Construcoes LTDA</xNome>
        </toma>
        <serv>
          <cServ>
            <cTribNac>070202</cTribNac>
            <xDescServ>Preliminary renovation services</xDescServ>
            <cNBS>101011100</cNBS>
          </cServ>
          <obra><cObra>CNO-9876</cObra></obra>
        </serv>
        <valores>
          <vServPrest><vServ>20970.00</vServ></vServPrest>
          <trib>
            <tribMun><tribISSQN>1</tribISSQN><tpRetISSQN>1</tpRetISSQN></tribMun>
          </trib>
        </valores>
        <IBSCBS>
          <finNFSe>0</finNFSe>
          <indFinal>1</indFinal>
          <cIndOp>020101</cIndOp>
          <indDest>0</indDest>
          <valores><trib><gIBSCBS><CST>000</CST>
            <cClassTrib>000001</cClassTrib></gIBSCBS></trib></valores>
        </IBSCBS>
      </infDPS>
    </DPS>
  </infNFSe>
</NFSe>
""".encode()


def _reform_nfse_xml(nt009_layout=False):
    """Minimal national NFS-e with the IBS/CBS layout of a real inbound note.

    ``nt009_layout`` writes CST and cClassTrib under ``valores/trib``, where
    leiaute 1.04.01 (NT 009) puts them. The default keeps them inside the
    ``gIBSCBS`` group of the previous layout, as notes already authorized do.
    """
    key = "3" * 50
    classification = (
        "<valores><trib><CST>200</CST><cClassTrib>200052</cClassTrib>"
        "<gIBSCBS><cCredPres>01</cCredPres></gIBSCBS></trib></valores>"
        if nt009_layout
        else "<valores><trib><gIBSCBS><CST>200</CST>"
        "<cClassTrib>200052</cClassTrib></gIBSCBS></trib></valores>"
    )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse">
  <infNFSe Id="NFS{key}">
    <nNFSe>313</nNFSe>
    <cLocIncid>3205200</cLocIncid>
    <dhProc>2026-10-02T00:00:00-03:00</dhProc>
    <emit><CNPJ>31372555000198</CNPJ><xNome>Provider</xNome></emit>
    <valores>
      <vBC>3914.00</vBC>
      <pAliqAplic>5.00</pAliqAplic>
      <vISSQN>195.70</vISSQN>
      <vTotalRet>240.71</vTotalRet>
      <vLiq>3673.29</vLiq>
    </valores>
    <IBSCBS>
      <valores>
        <vBC>3575.44</vBC>
        <uf>
          <pIBSUF>0.10</pIBSUF>
          <pRedAliqUF>30.00</pRedAliqUF>
          <pAliqEfetUF>0.07</pAliqEfetUF>
        </uf>
        <mun>
          <pIBSMun>0.00</pIBSMun>
          <pRedAliqMun>30.00</pRedAliqMun>
          <pAliqEfetMun>0.00</pAliqEfetMun>
        </mun>
        <fed>
          <pCBS>0.90</pCBS>
          <pRedAliqCBS>30.00</pRedAliqCBS>
          <pAliqEfetCBS>0.63</pAliqEfetCBS>
        </fed>
      </valores>
      <totCIBS>
        <gIBS>
          <vIBSTot>2.50</vIBSTot>
          <gIBSUFTot><vIBSUF>2.50</vIBSUF></gIBSUFTot>
          <gIBSMunTot><vIBSMun>0.00</vIBSMun></gIBSMunTot>
        </gIBS>
        <gCBS><vCBS>22.53</vCBS></gCBS>
      </totCIBS>
    </IBSCBS>
    <DPS>
      <infDPS>
        <dhEmi>2026-10-02T00:00:00-03:00</dhEmi>
        <serie>49999</serie>
        <nDPS>313</nDPS>
        <prest><CNPJ>{PROVIDER_CNPJ}</CNPJ><xNome>Provider Test</xNome></prest>
        <toma><CNPJ>21244424000171</CNPJ><xNome>Taker</xNome></toma>
        <serv><cServ>
          <cTribNac>070101</cTribNac>
          <xDescServ>Engineering</xDescServ>
          <cNBS>114039000</cNBS>
        </cServ></serv>
        <valores>
          <vServPrest><vServ>3914.00</vServ></vServPrest>
          <trib>
            <tribMun><tribISSQN>1</tribISSQN><tpRetISSQN>1</tpRetISSQN></tribMun>
            <tribFed>
              <piscofins>
                <CST>01</CST>
                <vBCPisCofins>3914.00</vBCPisCofins>
                <pAliqPis>0.65</pAliqPis>
                <pAliqCofins>3.00</pAliqCofins>
                <vPis>25.44</vPis>
                <vCofins>117.42</vCofins>
                <tpRetPisCofins>3</tpRetPisCofins>
              </piscofins>
              <vRetIRRF>58.71</vRetIRRF>
              <vRetCSLL>182.00</vRetCSLL>
            </tribFed>
          </trib>
        </valores>
        <IBSCBS>
          {classification}
        </IBSCBS>
      </infDPS>
    </DPS>
  </infNFSe>
</NFSe>
""".encode()
