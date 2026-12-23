# Copyright 2025 - TODAY Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import base64
import os

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged

from odoo.addons import l10n_br_account_nfe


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

    def _nfe_sample_bytes(self):
        file_path = os.path.join(
            l10n_br_account_nfe.__path__[0],
            "tests",
            "nfe",
            "35231149647316000169550010000661061151600085-nfe.xml",
        )
        with open(file_path, "rb") as file:
            return file.read()

    def test_import_in_nfe_completes_existing_bill(self):
        """A draft vendor bill with the XML number receives that NF-e."""
        sample = base64.b64encode(self._nfe_sample_bytes())
        # Form only keeps fields that are on the view. The legal name is not,
        # so read it from the onchange before creating the missing supplier.
        # The second pass finds the supplier created on the first one.
        partner = self.env["res.partner"]
        probe = self.env["l10n_br_fiscal.document.import.wizard"]
        for _attempt in range(2):
            probe = self.env["l10n_br_fiscal.document.import.wizard"].create(
                {"file": sample}
            )
            probe._onchange_file()
            partner = probe.issuer_partner_id
            if not partner:
                partner = self.env["res.partner"].create(
                    {
                        "name": probe.issuer_legal_name
                        or probe.issuer_name
                        or "NF-e supplier",
                        "legal_name": probe.issuer_legal_name,
                        "vat": probe.issuer_cnpj,
                        "is_company": True,
                        "country_id": self.env.ref("base.br").id,
                    }
                )
        purchase_journals = self.env["account.journal"].search(
            [
                ("company_id", "=", self.env.company.id),
                ("type", "=", "purchase"),
            ]
        )
        company = self.company
        journal = self.env["account.journal"]
        if "l10n_latam_use_documents" in purchase_journals._fields:
            # Other test classes may leave another active company. Create the
            # journal without the onchange resetting its company or document flag.
            journal = (
                self.env["account.journal"]
                .with_context(default_company_id=company.id)
                .create(
                    {
                        "name": "NF-e Import Purchases",
                        "code": "NFEB",
                        "type": "purchase",
                        "company_id": company.id,
                        "l10n_latam_use_documents": True,
                    }
                )
            )
            document_type = self.env.ref("l10n_br_fiscal.document_55")
            country = company.country_id
            if country.code != "BR":
                country = company.account_fiscal_country_id
            if not self.env["l10n_latam.document.type"].search_count(
                [("code", "=", document_type.code), ("country_id", "=", country.id)]
            ):
                self.env["l10n_latam.document.type"].create(
                    {
                        "name": document_type.name,
                        "code": document_type.code,
                        "country_id": country.id,
                        "internal_type": "invoice",
                        "doc_code_prefix": "NFe",
                    }
                )
        bill_form = Form(
            self.env["account.move"].with_context(
                default_move_type="in_invoice",
                default_company_id=company.id,
            )
        )
        if journal:
            bill_form.journal_id = journal
        bill_form.partner_id = partner
        bill_form.invoice_date = fields.Date.from_string("2023-11-16")
        bill_form.document_type_id = self.env.ref("l10n_br_fiscal.document_55")
        bill_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        bill_form.document_number = probe.document_number
        bill_form.document_serie = probe.document_serie
        if journal:
            # Fiscal onchanges can restore the company's default journal.
            bill_form.journal_id = journal
        if (
            "l10n_latam.document.type" in self.env
            and bill_form.l10n_latam_use_documents
            and not bill_form.l10n_latam_document_type_id
        ):
            bill_form.l10n_latam_document_type_id = self.env[
                "l10n_latam.document.type"
            ].search([("code", "=", "55"), ("country_id", "=", country.id)], limit=1)
        if (
            "l10n_latam.document.type" in self.env
            and bill_form.l10n_latam_use_documents
            and bill_form.l10n_latam_manual_document_number
        ):
            bill_form.l10n_latam_document_number = probe.document_number
        bill = bill_form.save()
        if "l10n_latam_use_documents" in bill._fields:
            self.assertTrue(bill.l10n_latam_use_documents)
            self.assertTrue(bill.l10n_latam_manual_document_number)
            self.assertEqual(bill.l10n_latam_document_number, probe.document_number)

        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create({})
        with Form(wizard) as import_form:
            import_form.file = sample
            import_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
            import_form.allow_product_creation = True
            self.assertEqual(import_form.target_move_id, bill)
        action = wizard.action_import_and_open_move()
        move = self.env["account.move"].browse(action["res_id"])
        self.assertEqual(move, bill)
        self.assertEqual(
            move.document_key, "35231149647316000169550010000661061151600085"
        )
        self.assertTrue(move.imported_document)
        self.assertEqual(len(move.invoice_line_ids), 4)
        self.assertEqual(
            self.env["account.move"].search_count(
                [
                    ("partner_id", "=", move.partner_id.id),
                    ("move_type", "=", "in_invoice"),
                    ("document_key", "=", move.document_key),
                ]
            ),
            1,
        )
