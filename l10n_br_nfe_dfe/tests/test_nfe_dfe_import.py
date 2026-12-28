# Copyright (C) 2023 - TODAY Felipe Zago - KMEE
# Copyright 2026 Engenere (<https://engenere.one>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import base64
import zipfile
from io import BytesIO
from unittest import mock

from xsdata.formats.dataclass.transports import DefaultTransport

from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

from .test_nfe_dfe import (
    response_sucesso_individual,
    response_sucesso_multiplos,
)


def _bytes(string):
    return string.encode("utf-8") if isinstance(string, str) else string


@tagged("post_install", "-at_install")
class TestNFeDFe(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")

    def _search_dfe(self):
        return self.env["l10n_br_fiscal_dfe.dfe"].search(
            [("company_id", "=", self.company.id)]
        )

    @mock.patch.object(DefaultTransport, "post")
    def test_download_document_proc_nfe(self, _mock_post):
        _mock_post.return_value = _bytes(response_sucesso_individual)

        self.company.nfe_dfe_search_documents()
        dfe_docs = self.env["l10n_br_fiscal_dfe.document"].search(
            [("company_id", "=", self.company.id)]
        )

        access_key = "35200159594315000157550010000000012062777161"
        for doc in dfe_docs:
            action = doc.import_document()
            # The button now opens the same "Importar NF-e XML" wizard used
            # under Documentos > NF-e > Import, pre-filled with the
            # complete DF-e XML, instead of importing silently.
            self.assertEqual(
                action["res_model"], "l10n_br_fiscal.document.import.wizard"
            )
            self.assertEqual(action["target"], "new")
            complete = doc._get_complete_dfe()
            self.assertEqual(
                action["context"]["default_file"],
                complete.attachment_id.with_context(bin_size=False).datas,
            )

            wizard = (
                self.env["l10n_br_fiscal.document.import.wizard"]
                .with_company(self.company)
                .with_context(**action["context"])
                .create({})
            )
            # The webclient fires this onchange on form load to fill the
            # wizard from the pre-set "file"; simulate it here since create()
            # does not trigger onchange methods.
            wizard._onchange_file()
            wizard.action_import_and_open_document()

        self.assertEqual(len(self._search_dfe()), 1)
        fiscal_doc = self.env["l10n_br_fiscal.document"].search(
            [
                ("document_key", "=", access_key),
                ("company_id", "=", self.company.id),
            ],
            limit=1,
        )
        self.assertTrue(fiscal_doc, "Fiscal document should be created after import")
        self.assertEqual(fiscal_doc.document_key, access_key)
        self.assertEqual(_mock_post.call_count, 1)

        imported_dfe = dfe_docs.filtered(lambda d: d.access_key == access_key)
        imported_dfe.invalidate_recordset(["fiscal_document_id"])
        self.assertEqual(imported_dfe.fiscal_document_id, fiscal_doc)

        # Nothing was billed yet, so the button opens the fiscal document.
        action = imported_dfe.action_view_imported_document()
        self.assertEqual(action["res_model"], "l10n_br_fiscal.document")
        self.assertEqual(action["res_id"], fiscal_doc.id)

    @mock.patch.object(DefaultTransport, "post")
    def test_search_dfe_success(self, _mock_post):
        _mock_post.return_value = _bytes(response_sucesso_multiplos)

        self.company.nfe_dfe_search_documents()
        dfe_records = self._search_dfe()
        self.assertTrue(dfe_records)

        dfe_sorted = dfe_records.sorted(lambda record: record.nsu or "")
        dfe1, dfe2 = dfe_sorted

        self.assertEqual(dfe1.company_id, self.company)
        self.assertEqual(
            dfe1.access_key, "31201010588201000105550010038421171838422178"
        )
        self.assertEqual(dfe1.document_type_dfe, "summary")
        self.assertEqual(dfe1.nsu, "000000000000200")
        self.assertEqual(
            dfe1.display_name,
            "31201010588201000105550010038421171838422178 - Summary",
        )
        self.assertEqual(dfe1.dfe_document_id.color_status, "blue")
        self.assertEqual(dfe1.dfe_document_id.emitter, "ZAP GRAFICA E EDITORA EIRELI")
        self.assertEqual(dfe1.dfe_document_id.vat, "10.588.201/0001-05")
        self.assertEqual(
            dfe1.dfe_document_id.display_name,
            "31201010588201000105550010038421171838422178",
        )
        self.assertEqual(
            dfe1.dfe_document_id.access_key,
            "31201010588201000105550010038421171838422178",
        )

        self.assertEqual(dfe2.company_id, self.company)
        self.assertEqual(
            dfe2.access_key, "35200159594315000157550010000000012062777161"
        )
        self.assertEqual(dfe2.document_type_dfe, "complete")
        self.assertEqual(dfe2.dfe_document_id.emitter, "TESTE - Simples Nacional")
        self.assertEqual(dfe2.dfe_document_id.document_amount, 14.0)
        self.assertEqual(dfe2.dfe_document_id.vat, "59.594.315/0001-57")
        self.assertEqual(
            dfe2.dfe_document_id.access_key,
            "35200159594315000157550010000000012062777161",
        )
        self.assertEqual(
            dfe2.display_name,
            "35200159594315000157550010000000012062777161 - Complete",
        )
        self.assertEqual(dfe2.dfe_document_id.color_status, "green")
        self.assertEqual(
            dfe2.dfe_document_id.display_name,
            "35200159594315000157550010000000012062777161",
        )

    @mock.patch.object(DefaultTransport, "post")
    def test_generate_danfe(self, _mock_post):
        _mock_post.return_value = _bytes(response_sucesso_individual)
        self.company.nfe_dfe_search_documents()
        dfe_record = self._search_dfe()[0]

        # brazilfiscalreport truth-tests an ElementTree element while drawing
        # the watermark; the stdlib DeprecationWarning (py3.12+) is not
        # actionable here, so keep the CI log clean.
        with mute_logger("py.warnings"):
            result = dfe_record.dfe_document_id.make_pdf()

        self.assertEqual(result["type"], "ir.actions.act_url")
        self.assertTrue(result["url"].startswith("/web/content/"))
        self.assertIn("download=true", result["url"])

        # The PDF must be attached to an existing record: since 17.0 users
        # cannot read attachments of missing records (download gives 404)
        attachment_id = int(result["url"].split("/web/content/")[1].split("?")[0])
        attachment = self.env["ir.attachment"].browse(attachment_id)
        complete = dfe_record.dfe_document_id._get_complete_dfe()
        self.assertEqual(attachment.res_model, complete._name)
        self.assertEqual(attachment.res_id, complete.id)
        user = self.env.ref("base.user_admin")
        self.assertTrue(attachment.with_user(user).raw.startswith(b"%PDF"))

    @mock.patch.object(DefaultTransport, "post")
    def test_download_documents(self, _mock_post):
        _mock_post.return_value = _bytes(response_sucesso_multiplos)

        self.company.nfe_dfe_search_documents()
        dfe_sorted = self._search_dfe().sorted(lambda record: record.nsu or "")
        dfe1, dfe2 = dfe_sorted

        attachment_2 = self.env["ir.attachment"].search(
            [("res_id", "=", dfe2.id), ("res_model", "=", "l10n_br_fiscal_dfe.dfe")]
        )
        self.assertTrue(attachment_2)

        result_dfe1 = dfe1.action_download_xml()
        attachment_single_dfe1 = self._get_attachment_from_result(result_dfe1)
        self.assertTrue(attachment_single_dfe1)
        self.assertEqual(attachment_single_dfe1, dfe1.attachment_id)

        result_dfe2_access_key = dfe2.dfe_document_id.action_download_xml()
        attachment_single_dfe2_access_key = self._get_attachment_from_result(
            result_dfe2_access_key
        )
        self.assertTrue(attachment_single_dfe2_access_key)
        with self.assertRaises(UserError):
            dfe1.dfe_document_id.action_download_xml()

    def _get_attachment_from_result(self, result):
        _, _, _, att_id, _ = result["url"].split("/")
        return self.env["ir.attachment"].browse(int(att_id))

    @mock.patch.object(DefaultTransport, "post")
    def test_download_xmls_zip_success(self, _mock_post):
        """Zip download with complete NF-e documents should return a valid zip."""
        _mock_post.return_value = _bytes(response_sucesso_multiplos)
        self.company.nfe_dfe_search_documents()

        dfe_docs = self.env["l10n_br_fiscal_dfe.document"].search(
            [("company_id", "=", self.company.id)]
        )
        # Filter only documents that have a complete DFe
        docs_with_complete = dfe_docs.filtered(
            lambda d: any(r.document_type_dfe == "complete" for r in d.dfe_ids)
        )
        self.assertTrue(docs_with_complete)

        result = docs_with_complete.action_download_xmls_zip()

        self.assertEqual(result["type"], "ir.actions.act_url")
        self.assertIn("download=true", result["url"])
        self.assertIn("dfe_xmls.zip", result["url"])

        # Verify zip content
        att_id = int(result["url"].split("/")[3])
        attachment = self.env["ir.attachment"].browse(att_id)
        zip_data = base64.b64decode(attachment.with_context(bin_size=False).datas)
        with zipfile.ZipFile(BytesIO(zip_data), "r") as zf:
            self.assertTrue(zf.namelist(), "Zip should contain at least one file")
            for name in zf.namelist():
                self.assertTrue(name.endswith(".xml"))

    @mock.patch.object(DefaultTransport, "post")
    def test_download_xmls_zip_no_complete(self, _mock_post):
        """Zip download with only summary documents should raise UserError."""
        _mock_post.return_value = _bytes(response_sucesso_multiplos)
        self.company.nfe_dfe_search_documents()

        dfe_docs = self.env["l10n_br_fiscal_dfe.document"].search(
            [("company_id", "=", self.company.id)]
        )
        # Keep only documents without complete DFe
        docs_summary_only = dfe_docs.filtered(
            lambda d: not any(r.document_type_dfe == "complete" for r in d.dfe_ids)
        )
        self.assertTrue(docs_summary_only, "Should have at least one summary-only doc")

        with self.assertRaises(UserError):
            docs_summary_only.action_download_xmls_zip()
