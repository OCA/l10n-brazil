# Copyright 2025 - TODAY Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import base64
import os
import re
from unittest.mock import patch

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged

from odoo.addons import l10n_br_account_nfe
from odoo.addons.l10n_br_nfe.models.document_line import NFeLine


@tagged("post_install", "-at_install")
class NFeImportTest(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.user = cls.env["res.users"].create(
            {
                "name": "Because I am accountman!",
                "login": "accountman",
                "password": "accountman",
                "groups_id": [
                    # we purposely don't give Fiscal access rights now to ensure
                    # non fiscal operations are still allowed
                    Command.set(cls.env.user.groups_id.ids),
                    Command.link(cls.env.ref("account.group_account_manager").id),
                    Command.link(cls.env.ref("account.group_account_user").id),
                    Command.link(cls.env.ref("l10n_br_fiscal.group_user").id),
                    Command.link(cls.env.ref("l10n_br_nfe.group_manager").id),
                ],
            }
        )
        cls.user.partner_id.email = "accountman@test.com"
        companies = cls.env["res.company"].search([])
        cls.user.write(
            {
                "company_ids": [Command.set(companies.ids)],
                "company_id": cls.company.id,
            }
        )

        cls.env = cls.env(
            user=cls.user,
            context=dict(
                cls.env.context,
                tracking_disable=True,
                allowed_company_ids=[cls.company.id],
            ),
        )

    def test_import_in_nfe(self):
        file_path = os.path.join(
            l10n_br_account_nfe.__path__[0],
            "tests",
            "nfe",
            "35231149647316000169550010000661061151600085-nfe.xml",
        )
        with open(file_path, "rb") as file:
            file_content = file.read()

        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create({})
        with Form(wizard) as import_form:
            import_form.file = base64.b64encode(file_content)
            import_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
            import_form.allow_product_creation = True
            lines = import_form.imported_products_ids._records
        for line in lines:  # ensure testing consistency
            del line["id"]
            del line["product_id"]
            del line["ncm_internal"]
            del line["cfop_warning"]
            # The table of imported lines is decorated by the optional
            # l10n_br_fiscal_edi_import_match (the origin of each line): when
            # it is installed these columns are part of the dialog and of the
            # record set the form exposes.
            for decorated in (
                "match_source_id",
                "match_source_available",
                "match_source_product_matched",
                "match_source_conflict",
                "document_partner_order",
                "document_partner_order_line",
                "company_id",
                "issuer_partner_id",
            ):
                line.pop(decorated, None)
        self.assertEqual(len(lines), 4)
        kg_uom_id = self.env.ref("uom.product_uom_kgm").id
        milheiro_uom_id = self.env.ref("l10n_br_fiscal.UOM_MILHEIRO").id
        self.assertDictEqual(
            lines[0],
            {
                "icms_value": "487.90",
                "uom_conversion_factor": 1.0,
                "total": 4065.8,
                "new_cfop_id": False,
                "operation_line_id": False,
                "product_name": "PAPEL CELOFANE (CELULOSE) 35GSM 19x24CM",
                "icms_percent": "12.0000",
                "ipi_value": "132.14",
                "uom_com": "KG",
                "ncm_xml": "48111090",
                "cfop_xml": "6101",
                "ipi_percent": "3.2500",
                "price_unit_com": 58.0,
                "product_code": "1070147",
                "quantity_com": 70.1,
                "uom_internal": kg_uom_id,
            },
        )
        self.assertDictEqual(
            lines[1],
            {
                "icms_value": "412.70",
                "uom_conversion_factor": 1.0,
                "total": 3439.2,
                "new_cfop_id": False,
                "operation_line_id": False,
                "product_name": "PAVIO P/VELA VOTIVA 50 X 150MM (C102018007170)",
                "icms_percent": "12.0000",
                "ipi_value": "0.00",
                "uom_com": "MIL",
                "ncm_xml": "34060000",
                "cfop_xml": "6101",
                "ipi_percent": "0.0000",
                "price_unit_com": 57.32,
                "product_code": "B100618007170",
                "quantity_com": 60.0,
                "uom_internal": milheiro_uom_id,
            },
        )
        self.assertDictEqual(
            lines[2],
            {
                "quantity_com": 48.0,
                "uom_conversion_factor": 1.0,
                "icms_value": "330.16",
                "ncm_xml": "34060000",
                "icms_percent": "12.0000",
                "uom_internal": milheiro_uom_id,
                "cfop_xml": "6101",
                "product_code": "B101518007170",
                "ipi_value": "0.00",
                "product_name": "PAVIO P/VELA VOTIVA 57 X 150MM",
                "uom_com": "MIL",
                "price_unit_com": 57.32,
                "total": 2751.36,
                "new_cfop_id": False,
                "operation_line_id": False,
                "ipi_percent": "0.0000",
            },
        )
        self.assertDictEqual(
            lines[3],
            {
                "icms_value": "206.35",
                "uom_conversion_factor": 1.0,
                "total": 1719.6,
                "new_cfop_id": False,
                "operation_line_id": False,
                "product_name": "PAVIO P/VELA VOTIVA 50 X 140MM (C102018007160)",
                "icms_percent": "12.0000",
                "ipi_value": "0.00",
                "uom_com": "MIL",
                "ncm_xml": "34060000",
                "cfop_xml": "6101",
                "ipi_percent": "0.0000",
                "price_unit_com": 57.32,
                "product_code": "B100618007160",
                "quantity_com": 30.0,
                "uom_internal": milheiro_uom_id,
            },
        )

        action = wizard.action_import_and_open_move()
        move = self.env["account.move"].browse(action["res_id"])

        self.assertEqual(move.partner_id.name, "FORNECEDER NFE DEMO LTDA")
        # v18 stores the CNPJ unformatted in vat (cnpj_cpf was removed).
        self.assertEqual(move.partner_id.vat, "04712500000107")
        self.assertEqual(move.partner_id.l10n_br_ie_code, "078016350838")
        self.assertEqual(
            move.document_type_id, self.env.ref("l10n_br_fiscal.document_55")
        )
        self.assertEqual(
            move.fiscal_operation_id, self.env.ref("l10n_br_fiscal.fo_compras")
        )
        self.assertEqual(move.document_number, "66106")
        self.assertEqual(
            move.document_key, "35231149647316000169550010000661061151600085"
        )

        self.assertAlmostEqual(move.amount_price_gross, 11975.96, places=2)
        self.assertAlmostEqual(move.amount_discount_value, 0, places=2)
        self.assertAlmostEqual(move.amount_untaxed, 11975.96, places=2)
        self.assertAlmostEqual(move.amount_freight_value, 0, places=2)
        self.assertAlmostEqual(move.amount_insurance_value, 0, places=2)
        self.assertAlmostEqual(move.amount_other_value, 0, places=2)
        # v18 tax engine: amount_tax only reflects the price-excluded tax (IPI).
        # The price-included ICMS/PIS/COFINS are folded into amount_untaxed and
        # reported on the lines' *_value fields instead.
        self.assertAlmostEqual(move.amount_tax, 132.14, places=2)
        self.assertAlmostEqual(move.amount_total, 12108.10, places=2)

        self.assertEqual(len(move.invoice_line_ids), 4)

        # The wizard stamps the effective incoming date (DT_E_S in the SPED
        # bookkeeping), defaulting to the import date.
        self.assertTrue(move.fiscal_document_id.date_in_out)

        # The supplier declared CFOP 6101 (interstate sale); the de-para
        # recomputes it to the company's inbound CFOP, but partner_cfop_id
        # preserves the declared value for bookkeeping / SPED (C197).
        doc_line = move.fiscal_document_id.fiscal_line_ids[0]
        self.assertEqual(doc_line.partner_cfop_id.code, "6101")
        self.assertNotEqual(doc_line.cfop_id.code, "6101")

        self.assertEqual(
            move.invoice_line_ids[0].product_id.name,
            "PAPEL CELOFANE (CELULOSE) 35GSM 19x24CM",
        )
        self.assertEqual(move.invoice_line_ids[0].product_id.code, "1070147")
        self.assertEqual(move.invoice_line_ids[0].product_id.ncm_id.code, "4811.10.90")
        self.assertEqual(move.invoice_line_ids[0].quantity, 70.1)
        self.assertAlmostEqual(move.invoice_line_ids[0].fiscal_quantity, 70.1, places=2)
        self.assertAlmostEqual(move.invoice_line_ids[0].price_unit, 58.0, places=2)
        self.assertAlmostEqual(move.invoice_line_ids[0].fiscal_price, 58.0, places=2)
        self.assertAlmostEqual(
            move.invoice_line_ids[0].price_subtotal, 4065.80, places=2
        )
        self.assertEqual(move.invoice_line_ids[0].nfe40_xPed, "OC00589")
        self.assertEqual(move.invoice_line_ids[0].product_uom_id.code, "KG")

        self.assertEqual(
            move.invoice_line_ids[0].icms_tax_id.id,
            self.ref("l10n_br_fiscal.tax_icms_12"),
        )
        self.assertAlmostEqual(move.invoice_line_ids[0].icms_value, 487.90, places=2)
        self.assertEqual(
            move.invoice_line_ids[0].ipi_tax_id.id,
            self.ref("l10n_br_fiscal.tax_ipi_3_25"),
        )
        self.assertAlmostEqual(move.invoice_line_ids[0].ipi_value, 132.14, places=2)
        self.assertEqual(
            move.invoice_line_ids[0].pis_tax_id.id,
            self.ref("l10n_br_fiscal.tax_pis_0_65"),
        )
        self.assertAlmostEqual(move.invoice_line_ids[0].pis_value, 23.26, places=2)
        self.assertEqual(
            move.invoice_line_ids[0].cofins_tax_id.id,
            self.ref("l10n_br_fiscal.tax_cofins_3"),
        )
        self.assertEqual(
            move.invoice_line_ids[1].product_id.name,
            "PAVIO P/VELA VOTIVA 50 X 150MM (C102018007170)",
        )
        self.assertEqual(move.invoice_line_ids[1].product_id.code, "B100618007170")
        self.assertEqual(move.invoice_line_ids[1].product_id.ncm_id.code, "3406.00.00")
        self.assertEqual(move.invoice_line_ids[1].quantity, 60)
        self.assertAlmostEqual(move.invoice_line_ids[1].fiscal_quantity, 60, places=2)
        self.assertEqual(move.invoice_line_ids[1].product_uom_id.code, "MILHEI")
        self.assertAlmostEqual(
            move.invoice_line_ids[1].price_subtotal, 3439.20, places=2
        )

        self.assertEqual(len(move.due_line_ids), 3)
        self.assertAlmostEqual(move.due_line_ids[0].credit, 4035.63, places=2)
        self.assertAlmostEqual(move.due_line_ids[1].credit, 4035.63, places=2)
        self.assertAlmostEqual(move.due_line_ids[2].credit, 4036.84, places=2)

    def test_import_incomplete_document_is_blocked(self):
        """A document with a line missing its product/uom/qty/price must not
        be importable into an account move (SPED data integrity)."""
        file_path = os.path.join(
            l10n_br_account_nfe.__path__[0],
            "tests",
            "nfe",
            "35231149647316000169550010000661061151600085-nfe.xml",
        )
        with open(file_path, "rb") as file:
            file_content = file.read()

        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create({})
        with Form(wizard) as import_form:
            import_form.file = base64.b64encode(file_content)
            import_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
            import_form.allow_product_creation = True

        _binding, document = wizard._import_edoc()
        # Break one line to simulate an unmatched product.
        document.fiscal_line_ids[0].product_id = False
        with self.assertRaises(UserError):
            document._check_document_import()

    def _import_nfe_with_reduced_ibs_cbs(self):
        """Import the sample NF-e with its first item turned into a reduced
        IBS/CBS rate one (CST 200, cClassTrib 200047 with a 40% gRed)."""
        file_path = os.path.join(
            l10n_br_account_nfe.__path__[0],
            "tests",
            "nfe",
            "35231149647316000169550010000661061151600085-nfe.xml",
        )
        with open(file_path, encoding="utf-8") as file:
            xml = file.read()
        ibscbs_start = xml.index("<IBSCBS>")
        ibscbs_end = xml.index("</IBSCBS>") + len("</IBSCBS>")
        reduced_ibscbs = (
            "<IBSCBS><CST>200</CST><cClassTrib>200047</cClassTrib><gIBSCBS>"
            "<vBC>4065.80</vBC>"
            "<gIBSUF><pIBSUF>0.1000</pIBSUF>"
            "<gRed><pRedAliq>40.0000</pRedAliq><pAliqEfet>0.0600</pAliqEfet></gRed>"
            "<vIBSUF>2.44</vIBSUF></gIBSUF>"
            "<gIBSMun><pIBSMun>0.0000</pIBSMun>"
            "<gRed><pRedAliq>40.0000</pRedAliq><pAliqEfet>0.0000</pAliqEfet></gRed>"
            "<vIBSMun>0.00</vIBSMun></gIBSMun>"
            "<vIBS>2.44</vIBS>"
            "<gCBS><pCBS>0.9000</pCBS>"
            "<gRed><pRedAliq>40.0000</pRedAliq><pAliqEfet>0.5400</pAliqEfet></gRed>"
            "<vCBS>21.96</vCBS></gCBS>"
            "</gIBSCBS></IBSCBS>"
        )
        xml = xml[:ibscbs_start] + reduced_ibscbs + xml[ibscbs_end:]

        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create({})
        with Form(wizard) as import_form:
            import_form.file = base64.b64encode(xml.encode())
            import_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
            import_form.allow_product_creation = True
        action = wizard.action_import_and_open_move()
        return self.env["account.move"].browse(action["res_id"])

    def test_import_in_nfe_ibs_cbs_rate_reduction(self):
        """The reduced rate item keeps its XML tax classification after the
        wizard sets the fiscal operation, as the taxes do, and gets the IBS/CBS
        taxes with the gRed reduction; the amount due is the NF-e total."""
        move = self._import_nfe_with_reduced_ibs_cbs()

        line = move.invoice_line_ids[0]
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
        self.assertAlmostEqual(line.ibs_value, 2.44, places=2)
        self.assertAlmostEqual(line.cbs_value, 21.96, places=2)
        # the amount due is the NF-e total, as in test_import_in_nfe
        self.assertAlmostEqual(move.amount_total, 12108.10, places=2)
        self.assertAlmostEqual(sum(move.due_line_ids.mapped("credit")), 12108.10, 2)

    # PIS/COFINS bases of the 4 lines of the file and the credit at
    # 1,65% / 7,6% on them
    PISCOFINS_BASES = (3577.90, 3026.50, 2421.20, 1513.25)
    PIS_CREDITS = (59.04, 49.94, 39.95, 24.97)
    COFINS_CREDITS = (271.92, 230.01, 184.01, 115.01)

    def _piscofins_file_content(self, pis_block=None, supplier_pis_rate=None):
        file_path = os.path.join(
            l10n_br_account_nfe.__path__[0],
            "tests",
            "nfe",
            "35231149647316000169550010000661061151600085-nfe.xml",
        )
        with open(file_path, "rb") as file:
            file_content = file.read()
        if supplier_pis_rate:
            self.assertIn(b"<pPIS>0.6500</pPIS>", file_content)
            file_content = file_content.replace(
                b"<pPIS>0.6500</pPIS>", b"<pPIS>%s</pPIS>" % supplier_pis_rate
            )
        if pis_block:
            file_content, count = re.subn(
                rb"<PIS>.*?</PIS>", pis_block, file_content, flags=re.S
            )
            self.assertTrue(count)
        return file_content

    def _import_wizard(self, file_content, operation_xmlid="l10n_br_fiscal.fo_compras"):
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create({})
        with Form(wizard) as import_form:
            import_form.file = base64.b64encode(file_content)
            import_form.fiscal_operation_id = self.env.ref(operation_xmlid)
            import_form.allow_product_creation = True
        return wizard

    def _import_piscofins_move(self, file_content):
        action = self._import_wizard(file_content).action_import_and_open_move()
        return self.env["account.move"].browse(action["res_id"])

    def _import_piscofins_document(self, file_content, **kwargs):
        _binding, document = self._import_wizard(file_content, **kwargs)._import_edoc()
        return document

    def _set_non_cumulative_company(self, map_piscofins, company=None):
        """Turn the buyer into a non-cumulative (Lucro Real) company."""
        company = (company or self.company).sudo()
        company.tax_definition_ids.filtered(
            lambda d: d.tax_group_id
            in (
                self.env.ref("l10n_br_fiscal.tax_group_pis")
                | self.env.ref("l10n_br_fiscal.tax_group_cofins")
            )
        ).unlink()
        company.piscofins_id = self.env.ref(
            "l10n_br_fiscal.tax_pis_cofins_nao_columativo"
        )
        company.nfe_import_map_piscofins = map_piscofins

    def _assert_payable_is_document_total(self, move):
        payable = sum(
            move.line_ids.filtered(
                lambda line: line.display_type == "payment_term"
            ).mapped("credit")
        )
        self.assertAlmostEqual(move.amount_total, 12108.10, places=2)
        self.assertAlmostEqual(payable, 12108.10, places=2)

    def _booked_tax(self, move, tax_group_xmlid):
        fiscal_group = self.env.ref(tax_group_xmlid)
        return sum(
            move.line_ids.filtered(
                lambda line: line.tax_line_id.tax_group_id.fiscal_tax_group_id
                == fiscal_group
            ).mapped("balance")
        )

    def _assert_supplier_piscofins(self, lines):
        """The rates of the file (0,65% / 3%, CST 01) are kept."""
        pis_tax = self.env.ref("l10n_br_fiscal.tax_pis_0_65")
        cofins_tax = self.env.ref("l10n_br_fiscal.tax_cofins_3")
        self.assertEqual(lines.mapped("pis_tax_id"), pis_tax)
        self.assertEqual(lines.mapped("cofins_tax_id"), cofins_tax)
        self.assertEqual(lines.mapped("pis_cst_id.code"), ["01"])
        self.assertEqual(lines.mapped("pis_value"), [23.26, 19.67, 15.74, 9.84])
        self.assertAlmostEqual(lines[0].cofins_value, 107.34, places=2)

    def test_import_in_nfe_map_piscofins(self):
        """A non-cumulative buyer books its own PIS/COFINS credit
        (1,65% / 7,6% with the incoming CST) on the base of the file,
        not the rates of a cumulative supplier (0,65% / 3%)."""
        self._set_non_cumulative_company(map_piscofins=True)
        move = self._import_piscofins_move(self._piscofins_file_content())

        lines = move.invoice_line_ids
        self.assertEqual(
            lines.mapped("pis_tax_id"), self.env.ref("l10n_br_fiscal.tax_pis_1_65")
        )
        self.assertEqual(
            lines.mapped("cofins_tax_id"),
            self.env.ref("l10n_br_fiscal.tax_cofins_7_6"),
        )
        self.assertEqual(lines.mapped("pis_cst_id.code"), ["50"])
        self.assertEqual(lines.mapped("cofins_cst_id.code"), ["50"])
        self.assertEqual(set(lines.mapped("pis_percent")), {1.65})
        self.assertEqual(set(lines.mapped("cofins_percent")), {7.6})
        self.assertEqual(tuple(lines.mapped("pis_base")), self.PISCOFINS_BASES)
        self.assertEqual(tuple(lines.mapped("pis_value")), self.PIS_CREDITS)
        self.assertEqual(tuple(lines.mapped("cofins_value")), self.COFINS_CREDITS)
        for line in lines:
            self.assertIn(line.pis_tax_id, line.fiscal_tax_ids)
            self.assertIn(line.cofins_tax_id, line.fiscal_tax_ids)

        self._assert_payable_is_document_total(move)
        # KNOWN GAP, not the desired behavior: the credit is booked on the
        # PIS/COFINS accounting taxes, whose amounts still come from the
        # accounting computation (base with the ICMS), not from the line
        # values (PIS lines total 173.90). Pinned here only until OCA #5156
        # (file values in the accounting entry) is merged; then assert the
        # booked amounts equal the line values (PIS_CREDITS / COFINS_CREDITS).
        self.assertAlmostEqual(
            self._booked_tax(move, "l10n_br_fiscal.tax_group_pis"), 197.61, places=2
        )
        self.assertAlmostEqual(
            self._booked_tax(move, "l10n_br_fiscal.tax_group_cofins"),
            910.17,
            places=2,
        )

    def test_import_in_nfe_keep_supplier_piscofins(self):
        """Without the option the rates of the file are kept."""
        self._set_non_cumulative_company(map_piscofins=False)
        move = self._import_piscofins_move(self._piscofins_file_content())
        self._assert_supplier_piscofins(move.invoice_line_ids)
        self._assert_payable_is_document_total(move)

    def test_import_in_nfe_map_piscofins_other_company(self):
        """The option of another company does not apply."""
        self._set_non_cumulative_company(map_piscofins=False)
        self.env.ref("l10n_br_base.empresa_lucro_real").sudo().write(
            {"nfe_import_map_piscofins": True}
        )
        document = self._import_piscofins_document(self._piscofins_file_content())
        self._assert_supplier_piscofins(document.fiscal_line_ids)

    def test_import_in_nfe_map_piscofins_sale_return(self):
        """A sale return is not a purchase: its PIS/COFINS are not mapped."""
        self._set_non_cumulative_company(map_piscofins=True)
        document = self._import_piscofins_document(
            self._piscofins_file_content(),
            operation_xmlid="l10n_br_fiscal.fo_devolucao_venda",
        )
        self._assert_supplier_piscofins(document.fiscal_line_ids)

    def test_import_in_nfe_map_piscofins_monophasic(self):
        """A PIS the supplier did not charge (CST 04, monophasic, no base)
        is not mapped to a credit."""
        self._set_non_cumulative_company(map_piscofins=True)
        document = self._import_piscofins_document(
            self._piscofins_file_content(
                pis_block=b"<PIS><PISNT><CST>04</CST></PISNT></PIS>"
            )
        )
        lines = document.fiscal_line_ids
        self.assertEqual(lines.mapped("pis_cst_id.code"), ["04"])
        self.assertEqual(set(lines.mapped("pis_value")), {0.0})
        # PIS and COFINS are remapped together: the COFINS (CST 01) keeps the
        # file too, and the lines are listed in the document message
        self.assertEqual(
            lines.mapped("cofins_tax_id"), self.env.ref("l10n_br_fiscal.tax_cofins_3")
        )
        self.assertEqual(lines.mapped("cofins_cst_id.code"), ["01"])
        self.assertEqual(lines.mapped("cofins_value"), [107.34, 90.79, 72.64, 45.40])
        self.assertTrue(document.message_ids.filtered("body"))

    def test_import_in_nfe_map_piscofins_other_cst(self):
        """A PIS with another CST (99) is not mapped, even with a base."""
        self._set_non_cumulative_company(map_piscofins=True)
        document = self._import_piscofins_document(
            self._piscofins_file_content(
                pis_block=b"<PIS><PISOutr><CST>99</CST><vBC>1000.00</vBC>"
                b"<pPIS>0.6500</pPIS><vPIS>6.50</vPIS></PISOutr></PIS>"
            )
        )
        lines = document.fiscal_line_ids
        self.assertEqual(lines.mapped("pis_cst_id.code"), ["99"])
        self.assertEqual(set(lines.mapped("pis_percent")), {0.65})
        self.assertEqual(set(lines.mapped("pis_value")), {6.50})

    def test_import_in_nfe_map_piscofins_without_base(self):
        """A taxed PIS (CST 01) declared without base keeps the file."""
        self._set_non_cumulative_company(map_piscofins=True)
        document = self._import_piscofins_document(
            self._piscofins_file_content(
                pis_block=b"<PIS><PISAliq><CST>01</CST><vBC>0.00</vBC>"
                b"<pPIS>0.6500</pPIS><vPIS>0.00</vPIS></PISAliq></PIS>"
            )
        )
        lines = document.fiscal_line_ids
        self.assertEqual(
            lines.mapped("pis_tax_id"), self.env.ref("l10n_br_fiscal.tax_pis_0_65")
        )
        self.assertEqual(lines.mapped("pis_cst_id.code"), ["01"])
        self.assertEqual(set(lines.mapped("pis_value")), {0.0})

    def test_import_in_nfe_unknown_pis_rate(self):
        """A PIS rate without any fiscal tax leaves no value without a tax:
        the amount payable stays the total of the document and the declared
        value is noted on the fiscal document."""
        self._set_non_cumulative_company(map_piscofins=False)
        move = self._import_piscofins_move(
            self._piscofins_file_content(supplier_pis_rate=b"3.0000")
        )
        lines = move.invoice_line_ids
        self.assertFalse(lines.mapped("pis_tax_id"))
        self.assertEqual(set(lines.mapped("pis_value")), {0.0})
        self.assertEqual(set(lines.mapped("pis_percent")), {3.0})
        self.assertEqual(tuple(lines.mapped("pis_base")), self.PISCOFINS_BASES)
        self._assert_payable_is_document_total(move)
        notes = "".join(move.fiscal_document_id.message_ids.mapped("body"))
        # structure only, the text is translatable: the message exists and
        # lists each declared value
        self.assertTrue(notes)
        for value in ("23.26", "19.67", "15.74", "9.84"):
            self.assertIn(value, notes)

    def test_import_in_nfe_unknown_pis_rate_mapped(self):
        """With the option, a PIS rate without any fiscal tax is replaced
        by the mapped one."""
        self._set_non_cumulative_company(map_piscofins=True)
        move = self._import_piscofins_move(
            self._piscofins_file_content(supplier_pis_rate=b"3.0000")
        )
        lines = move.invoice_line_ids
        self.assertEqual(
            lines.mapped("pis_tax_id"), self.env.ref("l10n_br_fiscal.tax_pis_1_65")
        )
        self.assertEqual(tuple(lines.mapped("pis_value")), self.PIS_CREDITS)
        self._assert_payable_is_document_total(move)

    def test_import_in_nfe_map_piscofins_only_one_mapped(self):
        """If only one of PIS and COFINS can be mapped, none is remapped: both
        keep the file and the lines are listed in the document message."""
        self._set_non_cumulative_company(map_piscofins=True)
        original = NFeLine._import_mapped_piscofins_vals

        def _no_pis(line, kind, tax):
            if kind == "pis":
                return {}
            return original(line, kind, tax)

        with patch.object(NFeLine, "_import_mapped_piscofins_vals", _no_pis):
            document = self._import_piscofins_document(self._piscofins_file_content())
        self._assert_supplier_piscofins(document.fiscal_line_ids)
        self.assertEqual(
            document.fiscal_line_ids.mapped("cofins_tax_id"),
            self.env.ref("l10n_br_fiscal.tax_cofins_3"),
        )
        notes = "".join(document.message_ids.mapped("body"))
        for line in document.fiscal_line_ids:
            self.assertIn(line.name, notes)
