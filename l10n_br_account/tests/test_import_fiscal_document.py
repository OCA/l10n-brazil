# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import base64
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form
from odoo.tests.common import tagged

from .common import AccountMoveBRCommon


@tagged("post_install", "-at_install")
class TestImportFiscalDocument(AccountMoveBRCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.document_type_55 = cls.env.ref("l10n_br_fiscal.document_55")
        if "l10n_latam.document.type" in cls.env:
            # Without a matching l10n_latam.document.type the import leaves
            # l10n_latam_document_type_id empty and the form then raises
            # "l10n_latam_document_type_id is a required field" as soon as the
            # journal uses documents (l10n_latam_invoice_document installed).
            cls._mirror_latam_document_type(cls.document_type_55)
        cls.fiscal_document_to_import = cls.env["l10n_br_fiscal.document"].create(
            {
                "fiscal_operation_id": cls.env.ref("l10n_br_fiscal.fo_compras").id,
                "document_type_id": cls.document_type_55.id,
                "document_serie": "1",
                "document_number": "4952",
                "document_date": fields.Date.from_string("2026-08-17"),
                "issuer": "partner",
                "partner_id": cls.partner_a.id,
                "fiscal_operation_type": "in",
            }
        )
        cls.env["l10n_br_fiscal.document.line"].create(
            {
                "document_id": cls.fiscal_document_to_import.id,
                "name": "Purchase Test",
                "product_id": cls.product_a.id,
                "fiscal_operation_type": "in",
                "fiscal_operation_id": cls.env.ref("l10n_br_fiscal.fo_compras").id,
                "fiscal_operation_line_id": cls.env.ref(
                    "l10n_br_fiscal.fo_compras_compras"
                ).id,
            }
        )
        # Let the import without sudo below run with the rights of a regular
        # billing user only.
        cls.env.user.groups_id |= cls.env.ref("account.group_account_invoice")
        cls.operation = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.operation_line = cls.env.ref("l10n_br_fiscal.fo_compras_compras")

    @classmethod
    def _mirror_latam_document_type(cls, document_type):
        fiscal_country = cls.company_data["company"].account_fiscal_country_id
        domain = [
            ("code", "=", document_type.code),
            ("country_id", "=", fiscal_country.id),
        ]
        if cls.env["l10n_latam.document.type"].search_count(domain):
            return
        cls.env["l10n_latam.document.type"].create(
            {
                "name": document_type.name,
                "code": document_type.code,
                "country_id": fiscal_country.id,
                "internal_type": "invoice",
                "doc_code_prefix": "NFe",
            }
        )

    def test_import_into_a_new_vendor_bill(self):
        move_form = (
            self.env["account.move"]
            .sudo()
            .import_fiscal_document(
                self.fiscal_document_to_import, move_type="in_invoice"
            )
        )
        move = self.env["account.move"].sudo().browse(move_form.id)

        self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(move.fiscal_document_id, self.fiscal_document_to_import)
        self.assertEqual(move.partner_id, self.partner_a)
        self.assertEqual(len(move.invoice_line_ids), 1)
        self.assertEqual(move.invoice_line_ids.product_id, self.product_a)
        self.assertEqual(
            move.amount_total, self.fiscal_document_to_import.fiscal_amount_total
        )

        if "l10n_latam.document.type" in self.env:
            self.assertTrue(move.journal_id.l10n_latam_use_documents)
            self.assertTrue(move.l10n_latam_manual_document_number)
            self.assertEqual(
                move.l10n_latam_document_type_id.code, self.document_type_55.code
            )
            self.assertEqual(
                move.l10n_latam_document_number,
                self.fiscal_document_to_import.document_number,
            )

    def test_import_without_sudo(self):
        # The very same import as a regular billing user: this only passes
        # because the ir.rule domain override in models/ir_rule.py keys its
        # ormcache on the allow_fiscal_access context (and fills the LATAM
        # fields the same way as the sudo import).
        move_form = self.env["account.move"].import_fiscal_document(
            self.fiscal_document_to_import, move_type="in_invoice"
        )
        move = self.env["account.move"].sudo().browse(move_form.id)
        self.assertEqual(move.move_type, "in_invoice")
        self.assertEqual(move.fiscal_document_id, self.fiscal_document_to_import)

    def test_import_into_a_new_customer_invoice(self):
        """A fiscal document issued by the company becomes a customer invoice."""
        document = self.env["l10n_br_fiscal.document"].create(
            {
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_venda").id,
                "document_type_id": self.document_type_55.id,
                "document_serie": "1",
                "document_number": "24873",
                "document_date": fields.Date.from_string("2026-01-05"),
                "issuer": "company",
                "partner_id": self.partner_a.id,
                "fiscal_operation_type": "out",
                "imported_document": True,
            }
        )
        self.env["l10n_br_fiscal.document.line"].create(
            {
                "document_id": document.id,
                "name": "Sale Test",
                "product_id": self.product_a.id,
                "fiscal_operation_type": "out",
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_venda").id,
                "fiscal_operation_line_id": self.env.ref(
                    "l10n_br_fiscal.fo_venda_venda"
                ).id,
            }
        )
        serie = self.env["l10n_br_fiscal.document.serie"].create(
            {
                "name": "Serie 1",
                "code": "1",
                "document_type_id": self.document_type_55.id,
                "company_id": document.company_id.id,
            }
        )
        move_form = (
            self.env["account.move"]
            .sudo()
            .import_fiscal_document(document, move_type="out_invoice")
        )
        move = self.env["account.move"].sudo().browse(move_form.id)

        self.assertEqual(move.move_type, "out_invoice")
        self.assertEqual(move.fiscal_document_id, document)
        self.assertEqual(move.document_serie_id, serie)
        self.assertEqual(move.document_number, "24873")
        self.assertEqual(move.date, move.invoice_date)
        self.assertEqual(move.invoice_line_ids.product_id, self.product_a)

    def test_import_customer_invoice_without_serie_is_refused(self):
        document = self.fiscal_document_to_import.copy(
            {
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_venda").id,
                "issuer": "company",
                "fiscal_operation_type": "out",
                "document_serie": "987",
            }
        )
        with self.assertRaises(UserError):
            self.env["account.move"].sudo().import_fiscal_document(
                document, move_type="out_invoice"
            )

    def _vendor_bill_for(self, document):
        move_form = (
            self.env["account.move"]
            .sudo()
            .import_fiscal_document(document, move_type="in_invoice")
        )
        return self.env["account.move"].sudo().browse(move_form.id)

    def _import_wizard(self, document):
        if not document.company_id:
            document.company_id = self.env.company
        return self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": document.company_id.id,
                "document_key": document.document_key,
            }
        )

    def test_a_linked_bill_blocks_the_import_confirmation(self):
        document = self.fiscal_document_to_import
        document.document_key = "35200159594315000157550010000000022062777169"
        move = self._vendor_bill_for(document)
        self.assertEqual(move.state, "draft")
        self.assertEqual(move.fiscal_document_id, document)
        before = self.env["account.move"].search_count([])
        with self.assertRaises(UserError) as blocked:
            self._import_wizard(document).with_context(
                lang="en_US"
            ).action_import_and_open_move()
        self.assertIn(
            move.with_context(lang="en_US").display_name, str(blocked.exception)
        )
        self.assertIn("linked", str(blocked.exception))
        self.assertEqual(self.env["account.move"].search_count([]), before)

    def test_a_posted_bill_blocks_the_import_confirmation(self):
        document = self.fiscal_document_to_import
        document.document_key = "35200159594315000157550010000000032062777166"
        move = self._vendor_bill_for(document)
        move.state = "posted"
        before = self.env["account.move"].search_count([])
        with self.assertRaises(UserError) as blocked:
            self._import_wizard(document).with_context(
                lang="en_US"
            ).action_import_and_open_move()
        self.assertIn(
            move.with_context(lang="en_US").display_name, str(blocked.exception)
        )
        self.assertIn("posted", str(blocked.exception))
        self.assertEqual(self.env["account.move"].search_count([]), before)

    def test_an_available_document_passes_the_bill_check(self):
        document = self.fiscal_document_to_import
        document.document_key = "35200159594315000157550010000000042062777163"
        self._import_wizard(document)._check_imported_bill_allowed()
        self.assertFalse(document._vendor_bill_import_block_reason())

    def test_a_file_without_a_key_is_read_before_the_bill_check(self):
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.env.company.id,
                "file": base64.b64encode(b"<xml/>"),
            }
        )
        with patch.object(type(wizard), "_onchange_file", autospec=True) as onchange:
            wizard._check_imported_bill_allowed()
        onchange.assert_called_once()

    def test_a_blocked_inbox_stops_the_wizard_before_the_bill(self):
        inbox_model = self.env.get("l10n_br_fiscal_dfe.document")
        if inbox_model is None:
            self.skipTest("The DF-e inbox is not installed.")
        key = "35200159594315000157550010000000992062777160"
        inbox_model.sudo().create(
            {
                "access_key": key,
                "company_id": self.env.company.id,
                "fiscal_type": "nfe",
                "document_state": "3",
            }
        )
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.env.company.id,
                "document_key": key,
                "file": base64.b64encode(b"<nfe/>"),
            }
        )
        with self.assertRaises(UserError) as blocked:
            wizard.with_context(lang="en_US")._check_imported_bill_allowed()
        self.assertEqual(
            str(blocked.exception),
            "This document was cancelled at the source.",
        )

    def _import_document_with_taxes_from_a_file(self, line_values=None):
        document = self.env["l10n_br_fiscal.document"].create(
            {
                "fiscal_operation_id": self.operation.id,
                "document_type_id": self.document_type_55.id,
                "document_serie": "1",
                "document_number": "4953",
                "document_date": fields.Date.from_string("2026-08-17"),
                "issuer": "partner",
                "partner_id": self.partner_a.id,
                "fiscal_operation_type": "in",
                "imported_document": True,
            }
        )
        default_line_values = {
            "document_id": document.id,
            "name": "Imported purchase line",
            "product_id": self.product_a.id,
            "quantity": 39,
            "price_unit": 100.0,
            "fiscal_operation_type": "in",
            "fiscal_operation_id": self.operation.id,
            "fiscal_operation_line_id": self.operation_line.id,
        }
        if line_values is None:
            line_values = {
                "icms_tax_id": self.env.ref("l10n_br_fiscal.tax_icms_nt").id,
                "icms_base": 3900.0,
                "icms_percent": 12.0,
                "icms_value": 468.0,
                "ipi_tax_id": self.env.ref("l10n_br_fiscal.tax_ipi_6_5").id,
                "ipi_base": 3900.0,
                "ipi_percent": 9.75,
                "ipi_value": 380.25,
            }
        self.env["l10n_br_fiscal.document.line"].create(
            {**default_line_values, **line_values}
        )
        move_form = (
            self.env["account.move"]
            .sudo()
            .import_fiscal_document(document, move_type="in_invoice")
        )
        return document, self.env["account.move"].sudo().browse(move_form.id)

    def test_the_tax_lines_carry_the_values_of_the_file(self):
        _document, move = self._import_document_with_taxes_from_a_file()
        tax_lines = move.line_ids.filtered(lambda line: line.display_type == "tax")
        tax_amounts = {
            line.tax_line_id.tax_group_id.fiscal_tax_group_id.tax_domain: line.debit
            for line in tax_lines
        }

        self.assertEqual(tax_amounts, {"icms": 468.0, "ipi": 380.25})

    def test_the_payment_term_of_an_imported_document_matches_the_file(self):
        document, move = self._import_document_with_taxes_from_a_file()
        payment_term_lines = move.line_ids.filtered(
            lambda line: line.display_type == "payment_term"
        )

        self.assertEqual(sum(payment_term_lines.mapped("credit")), 4280.25)
        self.assertEqual(document.amount_financial_total, 4280.25)

    def test_the_icmssn_credit_of_the_file_does_not_change_the_payment_term(self):
        # Simples Nacional supplier (CSOSN 101): pCredSN/vCredICMSSN is only
        # informative. As in a real import, the SN tax comes in icms_tax_id and
        # the line has no icmssn_tax_id.
        _document, move = self._import_document_with_taxes_from_a_file(
            {
                "quantity": 1,
                "price_unit": 1000.0,
                "icms_tax_id": self.env.ref(
                    "l10n_br_fiscal.tax_icms_sn_com_credito"
                ).id,
                "icms_cst_id": self.env.ref("l10n_br_fiscal.cst_icmssn_101").id,
                "icmssn_percent": 2.24,
                "icmssn_credit_value": 22.4,
            }
        )
        tax_lines = move.line_ids.filtered(lambda line: line.display_type == "tax")
        payment_term_lines = move.line_ids.filtered(
            lambda line: line.display_type == "payment_term"
        )

        self.assertFalse(tax_lines)
        self.assertEqual(sum(payment_term_lines.mapped("credit")), 1000.0)
        self.assertEqual(move.amount_residual, move.amount_total)
        self.assertEqual(move.amount_total, 1000.0)

    def test_a_withholding_added_on_an_imported_line_is_computed(self):
        """A withholding the file does not declare keeps being computed."""
        _document, move = self._import_document_with_taxes_from_a_file(
            {"quantity": 1, "price_unit": 1000.0}
        )
        wh_tax = self.env.ref("l10n_br_fiscal.tax_pis_wh_0_65")

        with Form(move) as move_form:
            with move_form.invoice_line_ids.edit(0) as line_form:
                line_form.pis_wh_tax_id = wh_tax

        move.invalidate_recordset()
        fiscal_line = move.invoice_line_ids.fiscal_document_line_id
        tax_lines = move.line_ids.filtered(
            lambda line: line.tax_line_id.tax_group_id.fiscal_tax_group_id.tax_domain
            == "pis_wh"
        )

        self.assertEqual(fiscal_line.amount_tax_withholding, 6.5)
        self.assertEqual(len(tax_lines), 1)
        self.assertAlmostEqual(abs(tax_lines.balance), 6.5, places=2)
        self.assertAlmostEqual(move.amount_total, 993.5, places=2)
        self.assertAlmostEqual(move.amount_residual, 993.5, places=2)

    def test_a_withholding_removed_on_an_imported_line_is_cleared(self):
        """Removing the withholding removes it from the invoice for good."""
        _document, move = self._import_document_with_taxes_from_a_file(
            {"quantity": 1, "price_unit": 1000.0}
        )
        wh_tax = self.env.ref("l10n_br_fiscal.tax_pis_wh_0_65")
        line = move.invoice_line_ids
        line.write(
            {"fiscal_tax_ids": [Command.set((line.fiscal_tax_ids | wh_tax).ids)]}
        )
        self.env.invalidate_all()
        fiscal_line = line.fiscal_document_line_id
        self.assertEqual(fiscal_line.amount_tax_withholding, 6.5)
        self.assertAlmostEqual(move.amount_total, 993.5, places=2)

        line.write({"fiscal_tax_ids": [Command.set([])]})
        self.env.invalidate_all()
        self.assertFalse(fiscal_line.pis_wh_tax_id)
        self.assertEqual(fiscal_line.amount_tax_withholding, 0.0)
        self.assertAlmostEqual(move.amount_total, 1000.0, places=2)
        self.assertAlmostEqual(move.amount_residual, 1000.0, places=2)

        # A later fiscal recompute must not bring the withholding back.
        line.write({"ncm_id": self.env.ref("l10n_br_fiscal.ncm_94013090").id})
        self.env.invalidate_all()
        self.assertFalse(fiscal_line.pis_wh_tax_id)
        self.assertEqual(fiscal_line.amount_tax_withholding, 0.0)
        self.assertAlmostEqual(move.amount_total, 1000.0, places=2)
        self.assertAlmostEqual(move.amount_residual, 1000.0, places=2)
        tax_lines = move.line_ids.filtered(
            lambda line: line.tax_line_id.tax_group_id.fiscal_tax_group_id.tax_domain
            == "pis_wh"
        )
        self.assertFalse(tax_lines)

    def test_a_withholding_removed_in_the_form_is_cleared(self):
        _document, move = self._import_document_with_taxes_from_a_file(
            {"quantity": 1, "price_unit": 1000.0}
        )
        wh_tax = self.env.ref("l10n_br_fiscal.tax_pis_wh_0_65")
        line = move.invoice_line_ids
        line.write({"fiscal_tax_ids": [Command.set(wh_tax.ids)]})

        with Form(move) as move_form:
            with move_form.invoice_line_ids.edit(0) as line_form:
                line_form.fiscal_tax_ids.remove(id=wh_tax.id)

        self.env.invalidate_all()
        fiscal_line = move.invoice_line_ids.fiscal_document_line_id
        self.assertFalse(fiscal_line.pis_wh_tax_id)
        self.assertFalse(fiscal_line.fiscal_tax_ids)
        self.assertEqual(fiscal_line.amount_tax_withholding, 0.0)
        self.assertAlmostEqual(move.amount_total, 1000.0, places=2)
        self.assertAlmostEqual(move.amount_residual, 1000.0, places=2)

    def _import_issued_at(self, issued_utc, user_tz):
        self.env.user.tz = user_tz
        self.fiscal_document_to_import.document_date = issued_utc
        move_form = self.env["account.move"].import_fiscal_document(
            self.fiscal_document_to_import, move_type="in_invoice"
        )
        return self.env["account.move"].sudo().browse(move_form.id)

    def _assert_day(self, move, day):
        self.assertEqual(move.invoice_date, fields.Date.from_string(day))
        self.assertEqual(move.date, fields.Date.from_string(day))

    def test_invoice_of_a_document_issued_at_night_has_the_day_of_the_file(self):
        # 2026-11-18T22:30-03:00 is stored as 2026-11-19 01:30 UTC
        move = self._import_issued_at("2026-11-19 01:30:00", "America/Sao_Paulo")
        self._assert_day(move, "2026-11-18")

    def test_invoice_of_a_document_issued_after_midnight_has_the_day_of_the_file(self):
        # 2026-11-18T01:00-03:00 is stored as 2026-11-18 04:00 UTC
        move = self._import_issued_at("2026-11-18 04:00:00", "America/Sao_Paulo")
        self._assert_day(move, "2026-11-18")

    def test_invoice_imported_from_a_file_has_the_day_of_the_issuer(self):
        # 2026-11-18T23:30-04:00 is stored as 2026-11-19 03:30 UTC
        self.env.user.tz = "UTC"
        document = self.fiscal_document_to_import
        document.document_date = "2026-11-19 03:30:00"
        xml = (
            b'<NFe xmlns="http://www.portalfiscal.inf.br/nfe"><infNFe><ide>'
            b"<dhEmi>2026-11-18T23:30:00-04:00</dhEmi></ide></infNFe></NFe>"
        )
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": self.env.company.id, "file": base64.b64encode(xml)}
        )
        with (
            patch.object(type(wizard), "_check_imported_bill_allowed"),
            patch.object(type(wizard), "_import_edoc", return_value=(None, document)),
            patch.object(type(document), "_check_document_import"),
        ):
            action = wizard.action_import_and_open_move()
        self._assert_day(
            self.env["account.move"].browse(action["res_id"]), "2026-11-18"
        )

    def test_user_without_timezone_does_not_change_the_day_of_the_invoice(self):
        move = self._import_issued_at("2026-11-19 01:30:00", False)
        self._assert_day(move, "2026-11-18")

    def test_payment_term_counts_from_the_day_of_the_file(self):
        term = self.env["account.payment.term"].create(
            {
                "name": "30 days",
                "line_ids": [
                    (0, 0, {"value": "percent", "value_amount": 100, "nb_days": 30})
                ],
            }
        )
        self.partner_a.property_supplier_payment_term_id = term
        move = self._import_issued_at("2026-11-19 01:30:00", "America/Sao_Paulo")
        self._assert_day(move, "2026-11-18")
        self.assertEqual(move.invoice_date_due, fields.Date.from_string("2026-12-18"))
