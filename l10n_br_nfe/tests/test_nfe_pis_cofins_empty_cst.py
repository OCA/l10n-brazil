# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re

from nfelib.nfe.bindings.v4_0.nfe_v4_00 import Nfe

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    SITUACAO_EDOC_A_ENVIAR,
    SITUACAO_EDOC_EM_DIGITACAO,
)

# An item without PIS/COFINS used to be exported with <CST>false</CST>, which the
# NF-e schema rejects, and the document stayed "a_enviar" with an XML error.
# The CST of the "no incidence" PIS/COFINS of 2027 is an accounting decision
# kept in data (company definitions): the exporter only has to follow the CST
# that the data carries.
ORIGINAL_KEY = "35260665910976000147550010000000011000000016"
# default of the accounting parameter: operation without incidence
CST_NO_INCIDENCE = "08"
# CSTs of PIS/COFINS without value (group PISNT/COFINSNT)
CST_NOT_TAXED = ("04", "06", "07", "08", "09")
# item without any PIS/COFINS tax (so, without CST)
NO_PIS_COFINS = {"pis_tax_id": False, "cofins_tax_id": False}


@tagged("post_install", "-at_install")
class TestNFePisCofinsEmptyCst(TransactionCase):
    """NF-e item without PIS/COFINS CST (the CST must never be exported empty)"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids += cls.company
        cls.env.user.company_id = cls.company
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente7_rs")
        cls.product = cls.env.ref("product.product_product_4c")
        cls.nfe = cls.env.ref("l10n_br_fiscal.document_55")
        cls.tax_pis = cls.env.ref("l10n_br_fiscal.tax_pis_1_65")
        cls.tax_cofins = cls.env.ref("l10n_br_fiscal.tax_cofins_7_6")
        cls.tax_pis_nt = cls.env.ref("l10n_br_fiscal.tax_pis_seminc")
        cls.tax_cofins_nt = cls.env.ref("l10n_br_fiscal.tax_cofins_seminc")

    def _create_document(self, document_date=False, operation=False):
        operation = operation or self.env.ref("l10n_br_fiscal.fo_venda")
        vals = {
            "partner_id": self.partner.id,
            "ind_final": "0",
            "document_type_id": self.nfe.id,
            "fiscal_operation_id": operation.id,
        }
        if document_date:
            vals["document_date"] = document_date
        return self.env["l10n_br_fiscal.document"].create(vals)

    def _create_line(self, document, price=200000.0, taxes=None):
        """Item of R$ 200.000,00. The PIS/COFINS
        taxes come from the fiscal mapping, unless a dict of pis_tax_id and
        cofins_tax_id is given."""
        line = self.env["l10n_br_fiscal.document.line"].create(
            {
                "document_id": document.id,
                "company_id": document.company_id.id,
                "partner_id": document.partner_id.id,
                "fiscal_operation_type": document.fiscal_operation_type,
                "fiscal_operation_id": document.fiscal_operation_id.id,
                "product_id": self.product.id,
                "price_unit": price,
                "fiscal_price": price,
                "quantity": 1,
                "fiscal_quantity": 1,
            }
        )
        if taxes:
            # separate write, so the compute of the taxes does not overwrite it
            line.write(taxes)
        return line

    def _create_no_incidence_definitions(
        self, date_start, tax_pis=None, tax_cofins=None
    ):
        """Company definitions of PIS and COFINS "no incidence" valid from a
        date: the way the 2027 configuration is delivered (data, not code)."""
        definitions = self.env["l10n_br_fiscal.tax.definition"]
        for tax in (tax_pis or self.tax_pis_nt) | (tax_cofins or self.tax_cofins_nt):
            definition = definitions.create(
                {
                    "type_in_out": "out",
                    "tax_group_id": tax.tax_group_id.id,
                    "is_taxed": False,
                    "is_debit_credit": True,
                    "custom_tax": True,
                    "tax_id": tax.id,
                    "cst_id": tax.cst_out_id.id,
                    "company_id": self.company.id,
                    "date_start": date_start,
                }
            )
            definition.action_approve()

    def _signed_xml(self, document):
        """The XML as it goes to SEFAZ (signed), exported by the document."""
        edoc = document.serialize()[0]
        certificate = document.company_id._get_br_certificate()
        return edoc.sign_xml(
            edoc.to_xml(),
            certificate.with_context(bin_size=False).content,
            certificate.pkcs12_password,
            edoc.infNFe.Id,
        )

    def assertValidNfeXml(self, document):
        xml = self._signed_xml(document)
        if isinstance(xml, bytes):
            xml = xml.decode()
        self.assertNotIn("<CST>false</CST>", xml)
        self.assertEqual(Nfe.schema_validation(xml), [])
        # compact the pretty printed XML to compare the tags
        return re.sub(r">\s+<", "><", xml)

    # --------------------------------------------------------------------
    # Item without PIS/COFINS: explicit error, nothing exported
    # --------------------------------------------------------------------

    def test_item_without_pis_cofins_blocks_the_confirmation(self):
        """The item has no PIS/COFINS CST: the NF-e is not confirmed (it used
        to be "a_enviar" with the XML error of <CST>false</CST>)."""
        document = self._create_document()
        line = self._create_line(document, taxes=NO_PIS_COFINS)
        self.assertFalse(line.pis_cst_id)
        self.assertFalse(line.cofins_cst_id)
        with self.assertRaisesRegex(UserError, "PIS / COFINS"):
            document.action_document_confirm()
        self.assertEqual(document.state_edoc, SITUACAO_EDOC_EM_DIGITACAO)
        self.assertFalse(document.send_file_id)
        self.assertFalse(document.xml_error_message)

    def test_error_lists_the_items_and_the_missing_taxes(self):
        """The message names each item and only the tax without CST."""
        document = self._create_document()
        self._create_line(
            document, taxes={"pis_tax_id": self.tax_pis.id, "cofins_tax_id": False}
        )
        self._create_line(document, taxes=NO_PIS_COFINS)
        self._create_line(
            document,
            taxes={"pis_tax_id": self.tax_pis.id, "cofins_tax_id": self.tax_cofins.id},
        )
        with self.assertRaises(UserError) as error:
            document._check_nfe_pis_cofins_cst()
        message = str(error.exception)
        self.assertIn("1: COFINS", message)
        self.assertIn("2: PIS / COFINS", message)
        self.assertNotIn("3: ", message)

    def test_export_never_writes_an_empty_cst(self):
        """Even without the check, the export raises instead of <CST>false</CST>."""
        document = self._create_document()
        self._create_line(document, taxes=NO_PIS_COFINS)
        with self.assertRaisesRegex(UserError, "no CST"):
            document.serialize()

    def test_item_without_cofins_cst_only(self):
        document = self._create_document()
        self._create_line(
            document, taxes={"pis_tax_id": self.tax_pis.id, "cofins_tax_id": False}
        )
        with self.assertRaisesRegex(UserError, "COFINS"):
            document._document_check()
        with self.assertRaisesRegex(UserError, "COFINS has no CST"):
            document.serialize()

    def test_item_without_pis_cofins_in_2027_omits_the_groups(self):
        """NF-e issued from 2027 on: no CST of either tax means the PIS and
        COFINS groups are not informed (rules Q01-20/S01-20, exception 2)."""
        document = self._create_document(document_date="2027-01-05 15:00:00")
        self._create_line(document, taxes=NO_PIS_COFINS)
        document.action_document_confirm()
        self.assertEqual(document.state_edoc, SITUACAO_EDOC_A_ENVIAR)
        xml = self.assertValidNfeXml(document)
        for tag in ("PIS", "COFINS"):
            self.assertNotIn(f"<{tag}>", xml)
            self.assertNotIn(f"<{tag}NT>", xml)
            self.assertNotIn(f"<{tag}Aliq>", xml)
            self.assertNotIn(f"<{tag}Outr>", xml)

    def test_item_with_one_cst_only_in_2027_is_blocked(self):
        document = self._create_document(document_date="2027-01-05 15:00:00")
        self._create_line(
            document, taxes={"pis_tax_id": self.tax_pis.id, "cofins_tax_id": False}
        )
        with self.assertRaisesRegex(UserError, "COFINS"):
            document._document_check()

    # --------------------------------------------------------------------
    # No incidence, CST from the data: valid XML with PISNT / COFINSNT
    # --------------------------------------------------------------------

    def test_company_definitions_no_incidence_2027_valid_xml(self):
        """With the company definitions "no incidence" of 2027 (CST 08 by
        default) the item has the CST and the XML is valid with PISNT and
        COFINSNT, with PIS/COFINS 0,00 on R$ 200.000,00."""
        self._create_no_incidence_definitions("2027-01-01")
        document = self._create_document(document_date="2027-01-05 15:00:00")
        # the taxes come from the definitions, not from the test
        line = self._create_line(document)
        self.assertEqual(line.pis_cst_id.code, CST_NO_INCIDENCE)
        self.assertEqual(line.cofins_cst_id.code, CST_NO_INCIDENCE)
        self.assertEqual(line.pis_value, 0.0)
        self.assertEqual(line.cofins_value, 0.0)

        document.action_document_confirm()
        self.assertEqual(document.state_edoc, SITUACAO_EDOC_A_ENVIAR)
        self.assertFalse(document.xml_error_message)
        xml = self.assertValidNfeXml(document)
        self.assertIn("<PISNT><CST>08</CST></PISNT>", xml)
        self.assertIn("<COFINSNT><CST>08</CST></COFINSNT>", xml)
        self.assertNotIn("<PISAliq>", xml)
        self.assertNotIn("<PISOutr>", xml)

    def test_the_cst_is_the_one_of_the_data(self):
        """Whatever CST the data carries goes to the XML: PISNT/COFINSNT for the
        CSTs without value, never a CST fixed in the code."""
        cst_model = self.env["l10n_br_fiscal.cst"]
        for code in CST_NOT_TAXED:
            with self.subTest(cst=code):
                cst_pis = cst_model.search(
                    [("tax_domain", "=", "pis"), ("code", "=", code)], limit=1
                )
                cst_cofins = cst_model.search(
                    [("tax_domain", "=", "cofins"), ("code", "=", code)], limit=1
                )
                tax_pis = self.tax_pis_nt.copy(
                    {
                        "name": f"PIS CST {code}",
                        "cst_in_id": cst_pis.id,
                        "cst_out_id": cst_pis.id,
                    }
                )
                tax_cofins = self.tax_cofins_nt.copy(
                    {
                        "name": f"COFINS CST {code}",
                        "cst_in_id": cst_cofins.id,
                        "cst_out_id": cst_cofins.id,
                    }
                )
                document = self._create_document(document_date="2027-01-05 15:00:00")
                self._create_line(
                    document,
                    taxes={"pis_tax_id": tax_pis.id, "cofins_tax_id": tax_cofins.id},
                )
                document.action_document_confirm()
                self.assertFalse(document.xml_error_message)
                xml = self.assertValidNfeXml(document)
                self.assertIn(f"<PISNT><CST>{code}</CST></PISNT>", xml)
                self.assertIn(f"<COFINSNT><CST>{code}</CST></COFINSNT>", xml)

    def test_taxed_2026_item_is_unchanged(self):
        """Regression: a 2026 item with PIS/COFINS keeps the same XML. On
        R$ 200.000,00: PIS 1,65% = 3.300,00 and COFINS 7,6% = 15.200,00."""
        document = self._create_document(document_date="2026-12-30 15:00:00")
        line = self._create_line(
            document,
            taxes={"pis_tax_id": self.tax_pis.id, "cofins_tax_id": self.tax_cofins.id},
        )
        self.assertEqual(line.pis_value, 3300.0)
        self.assertEqual(line.cofins_value, 15200.0)
        document.action_document_confirm()
        self.assertEqual(document.state_edoc, SITUACAO_EDOC_A_ENVIAR)
        self.assertFalse(document.xml_error_message)
        xml = self.assertValidNfeXml(document)
        self.assertIn("<PISAliq><CST>01</CST><vBC>200000.00</vBC>", xml)
        self.assertIn("<pPIS>1.6500</pPIS><vPIS>3300.00</vPIS></PISAliq>", xml)
        self.assertIn("<COFINSAliq><CST>01</CST><vBC>200000.00</vBC>", xml)
        self.assertIn("<pCOFINS>7.6000</pCOFINS><vCOFINS>15200.00</vCOFINS>", xml)

    # --------------------------------------------------------------------
    # Credit and debit notes do not inform PIS/COFINS (Q01-20/S01-20, exception 1)
    # --------------------------------------------------------------------

    def test_credit_note_without_pis_cofins_is_not_blocked(self):
        """NF-e of credit (finNFe 5) of the types without taxes has no PIS/COFINS
        group: the missing CST is not an error."""
        operation = self.env["l10n_br_fiscal.operation"].create(
            {
                "code": "NC-CST",
                "name": "Credit note without PIS/COFINS",
                "fiscal_operation_type": "in",
                "edoc_purpose": "5",
            }
        )
        document = self._create_document(operation=operation)
        document.write(
            {
                "edoc_refund_credit_type": "01",
                "document_related_ids": [
                    (
                        0,
                        0,
                        {
                            "document_type_id": self.nfe.id,
                            "document_key": ORIGINAL_KEY,
                        },
                    )
                ],
            }
        )
        line = self._create_line(document, taxes=NO_PIS_COFINS)
        self.assertFalse(line.pis_cst_id)
        self.assertIn("nfe40_PIS", document._nfe_note_forbidden_tax_groups())
        document._check_nfe_pis_cofins_cst()
        document._document_check()
        det = line._build_binding(
            spec_schema="nfe", spec_version="40", class_name="nfe.40.det"
        )
        self.assertIsNone(det.imposto.PIS)
        self.assertIsNone(det.imposto.COFINS)
