# Copyright (C) 2023 - TODAY Felipe Zago - KMEE
# Copyright 2026 Engenere (<https://engenere.one>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).
# pylint: disable=line-too-long

import base64
import gzip
from datetime import timedelta
from types import SimpleNamespace
from unittest import mock

from odoo import fields
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, new_test_user, tagged
from odoo.tests.common import TransactionCase

from odoo.addons.l10n_br_fiscal.tests.tools import load_fiscal_fixture_files
from odoo.addons.l10n_br_fiscal_dfe.tools import utils


def _nfe_access_key(body):
    """43-digit NF-e key body plus the mod-11 check digit."""
    weights = [2, 3, 4, 5, 6, 7, 8, 9]
    total = 0
    for index, digit in enumerate(reversed(body)):
        total += int(digit) * weights[index % 8]
    rest = total % 11
    check = 0 if rest < 2 else 11 - rest
    return body + str(check)


@tagged("post_install", "-at_install")
class TestDfeBase(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_fiscal_fixture_files(cls.env)
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")

    def test_utils_format_nsu(self):
        self.assertEqual(utils.format_nsu("100"), "000000000000100")
        self.assertEqual(utils.format_nsu("0"), "000000000000000")
        self.assertEqual(utils.format_nsu(200), "000000000000200")
        self.assertFalse(utils.format_nsu(None))
        self.assertFalse(utils.format_nsu(""))
        self.assertFalse(utils.format_nsu("abc"))

    def test_utils_mask_cnpj(self):
        self.assertFalse(utils.mask_cnpj(False))
        self.assertEqual(utils.mask_cnpj("1234"), "1234")
        self.assertEqual(utils.mask_cnpj("31282204000196"), "31.282.204/0001-96")

    def test_document_partner_id_matching(self):
        # Use a unique, fake CNPJ for testing to avoid collision with existing data
        unique_cnpj_digits = "31282204000196"
        unique_cnpj_formatted = "31.282.204/0001-96"

        # 14-digit CNPJ embedded in the access key (positions 6-20).
        # The key must be exactly 44 digits: a national NFS-e uses 50, and
        # the partner match only reads the NF-e layout.
        # Key format: 35(UF) + 20(Year) + 01(Month) + CNPJ + 55(Mod) + ...
        fake_key = f"352001{unique_cnpj_digits}550010000000001206277716"

        doc = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": fake_key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )

        partner = self.env["res.partner"].create(
            {
                "name": "Match Partner",
                "vat": unique_cnpj_formatted,
            }
        )

        # Force recompute
        doc._compute_partner_id()
        self.assertEqual(doc.partner_id, partner)

    def test_document_color_status(self):
        doc = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": "35200199999999999999550010000000019999999991",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        self.assertFalse(doc.color_status)

        doc.document_state = "2"  # Cancelled
        doc._compute_color_status()
        self.assertEqual(doc.color_status, "muted")

    def test_document_state_label_default_returns_raw_code(self):
        """Without a fiscal type specific override, the label is the raw code."""
        doc = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": "35200199999999999999550010000000019999999992",
                "company_id": self.company.id,
                "fiscal_type": "cte",
                "document_state": "42",
            }
        )
        self.assertEqual(doc.document_state_label, "42")

    def test_utilization_stays_empty_when_the_source_cancels(self):
        """An authorized inbox row is available until the source voids it."""
        doc = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": "35200199999999999999550010000000019999999993",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
            }
        )
        self.assertEqual(doc.utilization, "available")

        doc.document_state = False
        self.assertEqual(doc.utilization, "available")

        doc.document_state = "3"
        self.assertFalse(doc.utilization)

        doc.document_state = "2"
        self.assertFalse(doc.utilization)

    def test_xml_pretty_formatting(self):
        dfe = self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "access_key": "35200199999999999999550010000000019999999991",
                "company_id": self.company.id,
                "document_type_dfe": "complete",
                "fiscal_type": "nfe",
            }
        )
        dfe.attachment_id = self.env["ir.attachment"].create(
            {
                "name": "test.xml",
                "raw": b"<xml><test>1</test></xml>",
                "res_model": "l10n_br_fiscal_dfe.dfe",
                "res_id": dfe.id,
            }
        )
        self.assertTrue(dfe.xml_pretty)
        self.assertIn("test", dfe.xml_pretty)

    def test_dfe_log_with_string_and_bytes(self):
        result = mock.MagicMock()
        result.envio_xml = "<xml>request</xml>"
        result.retorno = None
        self.company._dfe_log("Test msg", result=result)

        log = self.env["l10n_br_fiscal_dfe.distribution_log"].search(
            [("company_id", "=", self.company.id)], limit=1
        )
        self.assertEqual(log.request_xml, "<xml>request</xml>")
        self.assertEqual(log.message, "Test msg")

    def test_dfe_validate_distribution_response(self):
        result = mock.MagicMock()
        result.resposta.cStat = "138"
        self.assertTrue(self.company._dfe_validate_distribution_response(result))

        result.resposta.cStat = "589"
        result.resposta.xMotivo = "Rejection Test"
        with self.assertRaises(ValidationError):
            self.company._dfe_validate_distribution_response(result, raise_message=True)

    def test_fiscal_document_link_follows_the_access_key(self):
        """An inbox row stays pending until a fiscal document has the same key."""
        access_key = _nfe_access_key("3524015959431500015755001000000001112345678")
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": access_key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        pending = self.env["l10n_br_fiscal_dfe.document"].search(
            [("id", "=", inbox.id), ("fiscal_document_id", "=", False)]
        )
        self.assertFalse(inbox.fiscal_document_id)
        self.assertEqual(pending, inbox)

        fiscal_document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "document_key": access_key,
            }
        )
        other_company = self.env.ref("l10n_br_base.empresa_simples_nacional")
        self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": other_company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "document_key": access_key,
            }
        )
        inbox.invalidate_recordset()
        self.assertEqual(inbox.fiscal_document_id, fiscal_document)
        linked = self.env["l10n_br_fiscal_dfe.document"].search(
            [("id", "=", inbox.id), ("fiscal_document_id", "=", False)]
        )
        self.assertFalse(linked)

    def test_import_block_reason_follows_the_source_state(self):
        document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": "35200159594315000157550010000000012062777160",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
            }
        )
        english = document.with_context(lang="en_US")
        self.assertFalse(english.import_block_reason)
        document.document_state = "3"
        self.assertEqual(
            english.import_block_reason,
            "This document was cancelled at the source.",
        )
        with self.assertRaises(UserError) as cancelled:
            english._check_import_allowed()
        self.assertEqual(
            str(cancelled.exception),
            "This document was cancelled at the source.",
        )
        document.document_state = "2"
        self.assertEqual(
            english.import_block_reason,
            "This document was denied at the source.",
        )
        document.document_state = "9"
        self.assertEqual(
            english.import_block_reason,
            "Only an authorized document can be imported.",
        )

    def test_a_complete_xml_without_a_source_state_is_blocked(self):
        access_key = _nfe_access_key("3520015959431500015755001000000008206277716")
        document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": access_key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        payload = self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "dfe_document_id": document.id,
                "access_key": access_key,
                "company_id": self.company.id,
                "document_type_dfe": "complete",
                "fiscal_type": "nfe",
            }
        )
        payload.attachment_id = self.env["ir.attachment"].create(
            {
                "name": "complete.xml",
                "raw": b"<nfe/>",
                "res_model": payload._name,
                "res_id": payload.id,
            }
        )
        self.assertEqual(
            document.with_context(lang="en_US").import_block_reason,
            "Only an authorized document can be imported.",
        )

    def test_an_authorized_document_uses_the_same_company_fiscal_document(self):
        access_key = _nfe_access_key("3520015959431500015755001000000009206277716")
        fiscal_document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "document_key": access_key,
            }
        )
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": access_key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
            }
        )
        self.assertEqual(inbox._same_company_fiscal_document(), fiscal_document)
        self.assertFalse(inbox._get_import_invoice_block_reason())

    def test_a_row_without_an_access_key_has_no_fiscal_document(self):
        inbox = self.env["l10n_br_fiscal_dfe.document"].new(
            {
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        self.assertFalse(inbox._same_company_fiscal_document())

    # ── Coverage of hooks, helpers and distribution engine ─────────────

    @staticmethod
    def _dfe_response(cstat, motivo="OK", ult=None, max_nsu=None):
        result = mock.MagicMock()
        result.envio_xml = False
        result.retorno = None
        result.resposta.cStat = cstat
        result.resposta.xMotivo = motivo
        result.resposta.ultNSU = ult
        result.resposta.maxNSU = max_nsu
        return result

    def test_utils_parse_gzip_xml(self):
        xml = b"<root><value>1</value></root>"
        payload = base64.b64encode(gzip.compress(xml))
        self.assertEqual(utils.parse_gzip_xml(payload).read(), xml)

    def test_res_users_self_fields(self):
        field = self.env["res.users"]._fields["dfe_notification"]
        self.assertTrue(field.user_writeable)

    def test_distribution_log_display_name(self):
        log = self.env["l10n_br_fiscal_dfe.distribution_log"].create(
            {
                "company_id": self.company.id,
                "log_type": "success",
                "message": "ok",
            }
        )
        self.assertTrue(log.display_name.startswith("[Success] "))
        self.assertRegex(log.display_name, r"\[\w+\] \d{2}/\d{2}/\d{4} \d{2}:\d{2}")

    def test_dfe_labels_display_and_attachment(self):
        dfe = self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "access_key": "key-1",
                "document_type_dfe": "complete",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "schema_type": "procNFe",
            }
        )
        self.assertFalse(dfe.event_type_dfe_label)
        self.assertEqual(dfe.display_name, "key-1 - Complete")
        dfe.event_type_dfe = "210200"
        self.assertEqual(dfe.event_type_dfe_label, "Confirmação da Operação")
        dfe.event_type_dfe = "999999"
        self.assertEqual(dfe.event_type_dfe_label, "Other (999999)")

        dfe.create_xml_attachment(b"<nfe><id>1</id></nfe>")
        self.assertTrue(dfe.attachment_id)
        self.assertEqual(dfe.attachment_id.name, "procNFe_key-1.xml")
        action = dfe.action_download_xml()
        self.assertEqual(action["type"], "ir.actions.act_url")
        self.assertIn(f"/web/content/{dfe.attachment_id.id}/", action["url"])
        self.assertIn("<nfe>", dfe.xml_pretty)

        invalid = self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "access_key": "key-2",
                "company_id": self.company.id,
            }
        )
        invalid.attachment_id = self.env["ir.attachment"].create(
            {
                "name": "invalid.xml",
                "raw": b"not xml at all",
                "res_model": invalid._name,
                "res_id": invalid.id,
            }
        )
        self.assertFalse(invalid.xml_pretty)

        empty = self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "access_key": "key-3",
                "company_id": self.company.id,
            }
        )
        empty.attachment_id = self.env["ir.attachment"].create(
            {
                "name": "empty.xml",
                "raw": False,
                "res_model": empty._name,
                "res_id": empty.id,
            }
        )
        self.assertFalse(empty.xml_pretty)

    def test_document_display_color_and_metadata(self):
        Document = self.env["l10n_br_fiscal_dfe.document"]
        dfe_model = self.env["l10n_br_fiscal_dfe.dfe"]
        plain = Document.create(
            {
                "access_key": "meta-key",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        self.assertFalse(plain.partner_id)
        self.assertFalse(plain.is_own_document)
        self.assertEqual(plain.display_name, "meta-key")
        self.assertFalse(plain.import_block_reason)
        plain.action_match_partner()
        self.assertFalse(plain.partner_id)

        plain._update_metadata({"document_state": "1"})
        self.assertEqual(plain.document_state, "1")
        dfe_model.create(
            {
                "dfe_document_id": plain.id,
                "document_type_dfe": "complete",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        plain._update_metadata({"document_state": "9"})
        self.assertEqual(plain.document_state, "1")
        plain._update_metadata({"document_state": "9"}, is_complete=True)
        self.assertEqual(plain.document_state, "9")
        plain.invalidate_recordset()
        self.assertEqual(plain.color_status, "green")

        summary_doc = Document.create(
            {
                "access_key": "summary-key",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        dfe_model.create(
            {
                "dfe_document_id": summary_doc.id,
                "document_type_dfe": "summary",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        summary_doc.invalidate_recordset()
        self.assertEqual(summary_doc.color_status, "blue")

    def test_document_download_actions_and_not_implemented(self):
        Document = self.env["l10n_br_fiscal_dfe.document"]
        doc = Document.create(
            {
                "access_key": "download-key",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        with self.assertRaises(UserError):
            doc.action_download_xml()
        with self.assertRaises(UserError):
            doc.action_download_xmls_zip()
        with self.assertRaises(NotImplementedError):
            doc.import_document()
        with self.assertRaises(NotImplementedError):
            doc.make_pdf()

        dfe = self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "dfe_document_id": doc.id,
                "document_type_dfe": "complete",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "schema_type": "procNFe",
                "access_key": "download-key",
            }
        )
        dfe.create_xml_attachment(b"<nfe><id>1</id></nfe>")
        action = doc.action_download_xml()
        self.assertIn("/web/content/", action["url"])
        zip_action = doc.action_download_xmls_zip()
        self.assertIn("dfe_xmls.zip", zip_action["url"])

    def test_search_fiscal_document_id_operators(self):
        Document = self.env["l10n_br_fiscal_dfe.document"]
        key = _nfe_access_key("3524015959431500015755001000000003112345678")
        fiscal = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "document_key": key,
            }
        )
        for operator, value in (("=", False), ("!=", False)):
            result = Document._search_fiscal_document_id(operator, value)
            self.assertEqual(result[0][0], "access_key")
            expected = "not in" if operator == "=" else "in"
            self.assertEqual(result[0][1], expected)
        self.assertEqual(
            Document._search_fiscal_document_id("in", [False])[0][1], "not in"
        )
        self.assertEqual(
            Document._search_fiscal_document_id("=", fiscal.id),
            [("access_key", "in", [key])],
        )
        self.assertEqual(
            Document._search_fiscal_document_id("not in", [fiscal.id]),
            [("access_key", "not in", [key])],
        )
        self.assertEqual(
            Document._search_fiscal_document_id("in", [fiscal.id]),
            [("access_key", "in", [key])],
        )
        self.assertEqual(
            Document._search_fiscal_document_id("!=", fiscal.id),
            [("access_key", "not in", [key])],
        )
        self.assertIs(Document._search_fiscal_document_id("ilike", "x"), NotImplemented)

    def _new_wizard(self, **vals):
        values = {"fiscal_type": "nfe", "company_id": self.company.id}
        values.update(vals)
        return self.env["dfe.specific.search.wizard"].create(values)

    def test_specific_search_wizard_helpers(self):
        with Form(
            self.env["dfe.specific.search.wizard"]
            .with_company(self.company)
            .with_context(default_fiscal_type="nfe")
        ) as form:
            form.access_key = "123.456"
            wizard = form.save()
        self.assertEqual(wizard.access_key, "123456")
        wizard = self._new_wizard()
        self.assertEqual(wizard._sanitize_access_key(None), "")
        self.assertEqual(wizard._sanitize_access_key("12.3a"), "123")
        with self.assertRaises(UserError):
            wizard._validate_access_key("")
        valid_key = _nfe_access_key("3524015959431500015755001000000004112345678")
        invalid_key = valid_key[:-1] + str((int(valid_key[-1]) + 1) % 10)
        with self.assertRaises(UserError):
            wizard._validate_access_key(invalid_key)
        wizard._validate_access_key(valid_key)
        with self.assertRaises(UserError):
            wizard._validate_nsu("")
        with self.assertRaises(UserError):
            wizard._validate_nsu("abc")
        with self.assertRaises(UserError):
            wizard._validate_nsu("000")
        self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "nsu": "000000000000123",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
            }
        )
        with self.assertRaises(UserError):
            wizard._validate_nsu("123")
        wizard._validate_nsu("456")

    def test_specific_search_wizard_actions(self):
        key = _nfe_access_key("3524015959431500015755001000000007112345678")
        wizard = self._new_wizard(access_key=key, search_type="access_key")
        with mock.patch.object(
            type(self.company), "_dfe_search_specific_document"
        ) as search:
            action = wizard.action_confirm_search()
        self.assertEqual(action["tag"], "display_notification")
        search.assert_called_once_with("nfe", access_key=key)

        wizard = self._new_wizard(search_type="nsu", nsu="789")
        with mock.patch.object(
            type(self.company), "_dfe_search_specific_document"
        ) as search:
            action = wizard.action_confirm_search()
        self.assertEqual(action["tag"], "display_notification")
        search.assert_called_once_with("nfe", nsu="789")

    def test_dfe_basic_helpers_and_hooks(self):
        company = self.company
        self.assertEqual(company._dfe_field_name("nfe", "last_nsu"), "nfe_last_nsu")
        self.assertFalse(company._dfe_get_typed_value("nfe", "last_nsu"))
        self.assertEqual(company._dfe_get_typed_value("nfe", "last_nsu", "x"), "x")
        with mock.patch.object(type(company), "write", return_value=True) as write:
            company._dfe_write_typed("nfe", {"last_nsu": "123"})
        write.assert_called_once_with({"nfe_last_nsu": "123"})
        with self.assertRaises(NotImplementedError):
            company._dfe_get_processor("nfe")

        processor = mock.MagicMock()
        processor.consultar_distribuicao.return_value = "resp"
        with mock.patch.object(
            type(company), "_dfe_get_processor", return_value=processor
        ):
            self.assertEqual(
                company._dfe_consultar_distribuicao("nfe", chave="1"), "resp"
            )
        processor.consultar_distribuicao.assert_called_once_with(chave="1")
        self.assertIsNone(company._dfe_extract_access_key(None, "procNFe"))
        self.assertIsNone(company._dfe_cron_xmlid("nfe"))
        self.assertEqual(
            company._dfe_document_action_xmlid("nfe"),
            "l10n_br_fiscal_dfe.dfe_document_action",
        )
        self.assertEqual(
            company._dfe_nsu_action_xmlid("nfe"),
            "l10n_br_fiscal_dfe.dfe_action",
        )
        self.assertEqual(
            company._dfe_log_action_xmlid("nfe"),
            "l10n_br_fiscal_dfe.dfe_distribution_log_action",
        )
        self.assertTrue(company._dfe_is_valid_nsu("000000000000123"))
        self.assertFalse(company._dfe_is_valid_nsu(False))
        self.assertFalse(company._dfe_is_valid_nsu("000000000000000"))

    def test_dfe_log_serializes_soap_envelopes(self):
        company = self.company
        result = mock.MagicMock()
        result.envio_xml = b"<env/>"
        result.retorno.content = b"<ret/>"
        company._dfe_log("soap-bytes", result=result, fiscal_type="nfe")
        log = self.env["l10n_br_fiscal_dfe.distribution_log"].search(
            [("company_id", "=", company.id), ("message", "=", "soap-bytes")]
        )
        self.assertEqual(log.request_xml, "<env/>")
        self.assertEqual(log.response_xml, "<ret/>")

        result = mock.MagicMock()
        result.envio_xml = "<env-str/>"
        result.retorno = None
        company._dfe_log("soap-str", result=result)
        log = self.env["l10n_br_fiscal_dfe.distribution_log"].search(
            [("company_id", "=", company.id), ("message", "=", "soap-str")]
        )
        self.assertEqual(log.request_xml, "<env-str/>")
        self.assertFalse(log.response_xml)

        result = mock.MagicMock()
        result.envio_xml = False
        result.retorno = SimpleNamespace(_content="<ret-str/>")
        company._dfe_log("soap-underscore", result=result, fiscal_type="nfe")
        log = self.env["l10n_br_fiscal_dfe.distribution_log"].search(
            [
                ("company_id", "=", company.id),
                ("message", "=", "soap-underscore"),
            ]
        )
        self.assertFalse(log.request_xml)
        self.assertEqual(log.response_xml, "<ret-str/>")

    def test_dfe_validate_distribution_no_docs(self):
        result = self._dfe_response("137", "Nenhum documento")
        with mock.patch.object(type(self.company), "_dfe_log") as log:
            self.assertFalse(self.company._dfe_validate_distribution_response(result))
        log.assert_called_once()

    def test_dfe_schedule_next_query_intervals(self):
        writes = []
        syncs = []

        def fake_write(self, fiscal_type, vals):
            writes.append((fiscal_type, vals))

        def fake_sync(self, fiscal_type):
            syncs.append(fiscal_type)

        before = fields.Datetime.now()
        with (
            mock.patch.object(type(self.company), "_dfe_write_typed", new=fake_write),
            mock.patch.object(
                type(self.company), "_dfe_sync_cron_nextcall", new=fake_sync
            ),
        ):
            for status_code, had_exception in (
                ("138", False),
                ("137", False),
                ("656", False),
                ("999", False),
                ("138", True),
            ):
                self.company._dfe_schedule_next_query(
                    status_code, "nfe", had_exception=had_exception
                )
        self.assertEqual(len(writes), 5)
        self.assertEqual(len(syncs), 5)
        expected = [600, 3660, 3660, 3660, 900]
        for (_ft, vals), seconds in zip(writes, expected, strict=True):
            delta = (vals["dfe_next_query"] - before).total_seconds()
            self.assertLessEqual(seconds - 60, delta)
            self.assertLessEqual(delta, seconds + 60)

    def test_dfe_sync_cron_nextcall(self):
        company = self.company
        company._dfe_sync_cron_nextcall("nfe")
        with mock.patch.object(
            type(company),
            "_dfe_cron_xmlid",
            return_value="l10n_br_fiscal_dfe.missing_cron",
        ):
            company._dfe_sync_cron_nextcall("nfe")
        cron = mock.MagicMock()
        cron.nextcall = None
        cron.sudo.return_value = cron
        found = mock.MagicMock()
        found.__getitem__.return_value = "2026-01-01 00:00:00"
        with (
            mock.patch.object(
                type(company),
                "_dfe_cron_xmlid",
                return_value="base.ir_cron_autovacuum",
            ),
            mock.patch.object(type(self.env), "ref", return_value=cron),
            mock.patch.object(type(company), "search", return_value=found),
        ):
            company._dfe_sync_cron_nextcall("nfe")
        self.assertEqual(cron.nextcall, "2026-01-01 00:00:00")

    def test_dfe_action_document_distribution(self):
        now = fields.Datetime.now()
        state = {
            "dfe_next_query": now + timedelta(minutes=10),
            "dfe_last_status_code": "138",
        }
        with (
            mock.patch.object(
                type(self.company),
                "_dfe_get_typed_value",
                new=lambda self, ft, base, default=False: state.get(base, default),
            ),
            mock.patch.object(
                type(self.company), "_dfe_document_distribution"
            ) as distribution,
        ):
            action = self.company.action_document_distribution("nfe")
        self.assertEqual(action["tag"], "display_notification")
        self.assertEqual(action["params"]["type"], "warning")
        self.assertIn("138", action["params"]["title"])
        distribution.assert_not_called()

        state = {}
        with (
            mock.patch.object(
                type(self.company),
                "_dfe_get_typed_value",
                new=lambda self, ft, base, default=False: state.get(base, default),
            ),
            mock.patch.object(
                type(self.company),
                "_dfe_document_distribution",
                return_value="sentinel",
            ) as distribution,
        ):
            self.assertEqual(
                self.company.action_document_distribution("nfe"), "sentinel"
            )
        distribution.assert_called_once_with("nfe")

    def test_dfe_search_specific_document(self):
        result = self._dfe_response(
            "138", "OK", ult="000000000000123", max_nsu="000000000000123"
        )
        with (
            mock.patch.object(
                type(self.company),
                "_dfe_consultar_distribuicao",
                return_value=result,
            ) as consultar,
            mock.patch.object(
                type(self.company), "_dfe_process_distribution"
            ) as process,
        ):
            self.company._dfe_search_specific_document("nfe", access_key="1" * 44)
        self.assertEqual(consultar.call_args.kwargs["chave"], "1" * 44)
        self.assertIsNone(consultar.call_args.kwargs["nsu_especifico"])
        process.assert_called_once_with(result.resposta, "nfe")

        with (
            mock.patch.object(
                type(self.company),
                "_dfe_consultar_distribuicao",
                return_value=result,
            ) as consultar,
            mock.patch.object(
                type(self.company), "_dfe_process_distribution"
            ) as process,
        ):
            self.company._dfe_search_specific_document("nfe", nsu="123")
        self.assertEqual(
            consultar.call_args.kwargs["nsu_especifico"], "000000000000123"
        )
        process.assert_called_once()

        no_docs = self._dfe_response("137", "Nenhum")
        with (
            mock.patch.object(
                type(self.company),
                "_dfe_consultar_distribuicao",
                return_value=no_docs,
            ),
            mock.patch.object(
                type(self.company), "_dfe_process_distribution"
            ) as process,
        ):
            self.company._dfe_search_specific_document("nfe", nsu="456")
        process.assert_not_called()

    def test_dfe_document_distribution_success(self):
        company = self.company
        state = {
            "last_nsu": False,
            "max_nsu": False,
            "dfe_next_query": False,
            "dfe_last_query": False,
        }
        writes = []
        calls = []
        responses = [
            self._dfe_response(
                "138", "OK", ult="000000000000123", max_nsu="000000000000123"
            )
        ]

        def fake_write(self, fiscal_type, vals):
            writes.append((fiscal_type, vals))
            state.update(vals)

        def fake_consultar(self, fiscal_type, **kwargs):
            calls.append(kwargs)
            return responses.pop(0)

        with (
            mock.patch.object(
                type(company),
                "_dfe_get_typed_value",
                new=lambda self, ft, base, default=False: state.get(base, default),
            ),
            mock.patch.object(type(company), "_dfe_write_typed", new=fake_write),
            mock.patch.object(
                type(company), "_dfe_consultar_distribuicao", new=fake_consultar
            ),
            mock.patch.object(type(company), "_dfe_process_distribution") as process,
        ):
            company._dfe_document_distribution("nfe")
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["ultimo_nsu"], "000000000000000")
        self.assertEqual(calls[0]["cnpj_cpf"], "81583054000129")
        process.assert_called_once()
        self.assertEqual(writes[0][1]["last_nsu"], "000000000000123")
        self.assertEqual(writes[0][1]["max_nsu"], "000000000000123")
        self.assertEqual(writes[0][1]["dfe_last_status_code"], "138")

    def test_dfe_document_distribution_error_and_cooldown(self):
        company = self.company
        state = {"dfe_next_query": False, "dfe_last_query": False}
        writes = []

        def fake_write(self, fiscal_type, vals):
            writes.append((fiscal_type, vals))

        def failing_consultar(self, fiscal_type, **kwargs):
            raise RuntimeError("network down")

        with (
            mock.patch.object(
                type(company),
                "_dfe_get_typed_value",
                new=lambda self, ft, base, default=False: state.get(base, default),
            ),
            mock.patch.object(type(company), "_dfe_write_typed", new=fake_write),
            mock.patch.object(
                type(company), "_dfe_consultar_distribuicao", new=failing_consultar
            ),
            mock.patch.object(type(company), "_dfe_process_distribution") as process,
        ):
            company._dfe_document_distribution("nfe")
        process.assert_not_called()
        self.assertEqual(writes[0][1]["last_nsu"], "0")
        self.assertEqual(writes[0][1]["dfe_last_status_code"], "")
        self.assertEqual(writes[0][1]["dfe_last_status"], "")
        self.assertLessEqual(
            (writes[1][1]["dfe_next_query"] - fields.Datetime.now()).total_seconds(),
            900,
        )

        future = fields.Datetime.now() + timedelta(minutes=5)
        with (
            mock.patch.object(
                type(company),
                "_dfe_get_typed_value",
                new=lambda self, ft, base, default=False: {
                    "dfe_next_query": future
                }.get(base, default),
            ),
            mock.patch.object(
                type(company), "_dfe_consultar_distribuicao"
            ) as consultar,
        ):
            company._dfe_document_distribution("nfe")
        consultar.assert_not_called()

    def test_dfe_document_distribution_no_docs_and_rate_limit(self):
        company = self.company
        writes = []

        def fake_write(self, fiscal_type, vals):
            writes.append(vals)

        for response, expected_nsu in (
            (self._dfe_response("137", "Nenhum"), "000000000000000"),
            (
                self._dfe_response("656", "Consumo indevido", ult="000000000000456"),
                "000000000000456",
            ),
        ):
            writes.clear()
            state = {"last_nsu": "abc"}
            with (
                mock.patch.object(
                    type(company),
                    "_dfe_get_typed_value",
                    new=lambda self, ft, base, default=False, state=state: state.get(
                        base, default
                    ),
                ),
                mock.patch.object(type(company), "_dfe_write_typed", new=fake_write),
                mock.patch.object(
                    type(company),
                    "_dfe_consultar_distribuicao",
                    return_value=response,
                ),
                mock.patch.object(
                    type(company), "_dfe_process_distribution"
                ) as process,
            ):
                company._dfe_document_distribution("nfe")
            process.assert_not_called()
            self.assertEqual(writes[0]["last_nsu"], expected_nsu)
            self.assertEqual(writes[0]["dfe_last_status_code"], response.resposta.cStat)

        state = {}
        responses = [
            self._dfe_response("138", "OK", ult=None, max_nsu=None),
            self._dfe_response("137", "Nenhum"),
        ]
        with (
            mock.patch.object(
                type(company),
                "_dfe_get_typed_value",
                new=lambda self, ft, base, default=False: state.get(base, default),
            ),
            mock.patch.object(type(company), "_dfe_write_typed", new=fake_write),
            mock.patch.object(
                type(company),
                "_dfe_consultar_distribuicao",
                side_effect=responses,
            ) as consultar,
            mock.patch.object(type(company), "_dfe_process_distribution"),
        ):
            company._dfe_document_distribution("nfe")
        self.assertEqual(consultar.call_count, 2)

    def test_dfe_notify_users(self):
        company = self.company
        Document = self.env["l10n_br_fiscal_dfe.document"]
        document = Document.create(
            {
                "access_key": "notify-key",
                "company_id": company.id,
                "fiscal_type": "nfe",
            }
        )
        company._dfe_notify_users(document, "nfe")
        user = new_test_user(
            self.env, login="dfe_notify_user", groups="base.group_user"
        )
        user.sudo().write(
            {
                "dfe_notification": True,
                "company_ids": [(4, company.id)],
            }
        )
        with mock.patch.object(
            type(self.env["mail.thread"]), "message_notify"
        ) as notify:
            company._dfe_notify_users(document, "nfe")
        notify.assert_called_once()
        with (
            mock.patch.object(
                type(company),
                "_dfe_document_action_xmlid",
                return_value="l10n_br_fiscal_dfe.missing_action",
            ),
            mock.patch.object(
                type(self.env["mail.thread"]), "message_notify"
            ) as notify,
        ):
            company._dfe_notify_users(document, "nfe")
        notify.assert_called_once()

    def test_dfe_banner_and_pending_imports(self):
        company = self.company.with_company(self.company)
        key = _nfe_access_key("3524015959431500015755001000000005112345678")
        Document = self.env["l10n_br_fiscal_dfe.document"]
        doc = Document.create(
            {
                "access_key": key,
                "company_id": company.id,
                "fiscal_type": "nfe",
            }
        )
        self.assertEqual(company._dfe_count_pending_imports("nfe"), 0)
        self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "dfe_document_id": doc.id,
                "document_type_dfe": "complete",
                "company_id": company.id,
                "fiscal_type": "nfe",
            }
        )
        self.assertEqual(company._dfe_count_pending_imports("nfe"), 1)
        data = company.dfe_get_banner_data("nfe")
        self.assertEqual(data["fiscal_type"], "nfe")
        self.assertTrue(data["never_queried"])
        self.assertEqual(data["pending_import_count"], 1)
        self.assertIsNotNone(data["nsu_action_id"])
        self.assertIsNotNone(data["log_action_id"])

        self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "document_key": key,
            }
        )
        self.assertEqual(company._dfe_count_pending_imports("nfe"), 0)
        self.assertEqual(company._dfe_count_pending_imports("cte"), 0)

        states = {
            "dfe_last_query": fields.Datetime.now() - timedelta(days=40),
            "last_nsu": "000000000000123",
            "max_nsu": "000000000000123",
            "auto_fetch": True,
            "environment": "2",
        }
        with mock.patch.object(
            type(company),
            "_dfe_get_typed_value",
            new=lambda self, ft, base, default=False: states.get(base, default),
        ):
            data = company.dfe_get_banner_data("nfe")
        self.assertGreater(data["inactivity_days"], 30)
        self.assertTrue(data["inactivity_warning"])
        self.assertTrue(data["is_homologation"])
        self.assertTrue(data["nsu_synced"])
        self.assertTrue(data["auto_fetch"])
        self.assertEqual(data["last_nsu"], "000000000000123")

    def test_dfe_company_actions_and_cron(self):
        company = self.company
        action = company.action_search_specific("nfe")
        self.assertEqual(action["res_model"], "dfe.specific.search.wizard")
        self.assertEqual(action["context"]["default_company_id"], company.id)
        self.assertEqual(action["context"]["default_fiscal_type"], "nfe")
        with mock.patch.object(
            type(company), "_dfe_document_distribution"
        ) as distribution:
            company.dfe_search_documents("nfe")
        distribution.assert_called_once_with("nfe")
        with mock.patch.object(
            type(company), "action_document_distribution", return_value="x"
        ) as act:
            self.assertEqual(self.env["res.company"].dfe_action_search_all("nfe"), "x")
        act.assert_called_once_with("nfe")
        with mock.patch.object(
            type(company), "action_search_specific", return_value="y"
        ) as act:
            self.assertEqual(
                self.env["res.company"].dfe_action_specific_search("nfe"), "y"
            )
        act.assert_called_once_with("nfe")

        delay = mock.MagicMock()
        with (
            mock.patch.object(type(company), "search", return_value=company),
            mock.patch.object(
                type(company), "with_delay", create=True, return_value=delay
            ),
        ):
            self.env["res.company"]._cron_dfe_search_documents("nfe")
        delay._dfe_document_distribution.assert_called_once_with("nfe")

    def test_dfe_process_distribution(self):
        company = self.company
        xml = b"<root><doc>1</doc></root>"
        gz = gzip.compress(xml)
        b64 = base64.b64encode(gz).decode()
        docs = [
            SimpleNamespace(value=gz, schema="procNFe_v4.00", NSU="101"),
            SimpleNamespace(valueOf_=b64, schema="resNFe_v4.00", NSU="0"),
            SimpleNamespace(value=None, valueOf_=None, schema="resNFe", NSU="102"),
            SimpleNamespace(value=gz, schema="procNFe_v4.00", NSU="101"),
        ]
        result = SimpleNamespace(loteDistDFeInt=SimpleNamespace(docZip=docs))
        Dfe = self.env["l10n_br_fiscal_dfe.dfe"]
        company._dfe_process_distribution(result, "nfe")
        records = Dfe.search(
            [
                ("company_id", "=", company.id),
                ("nsu", "in", ["000000000000101", False]),
            ]
        )
        complete = records.filtered(lambda r: r.nsu == "000000000000101")
        self.assertEqual(len(complete), 1)
        self.assertEqual(complete.schema_type, "procNFe")
        self.assertEqual(bytes(complete.attachment_id.raw), xml)
        self.assertTrue(records.filtered(lambda r: not r.nsu))

        existing = Dfe.create(
            {
                "access_key": "access-x",
                "schema_type": "procNFe",
                "company_id": company.id,
                "fiscal_type": "nfe",
            }
        )
        count_before = Dfe.search_count([("company_id", "=", company.id)])
        doc = SimpleNamespace(valueOf_=b64, schema="procNFe_v4.00", NSU="0")
        result = SimpleNamespace(loteDistDFeInt=SimpleNamespace(docZip=[doc]))
        with mock.patch.object(
            type(company),
            "_dfe_extract_access_key",
            return_value="access-x",
        ):
            company._dfe_process_distribution(result, "nfe")
        self.assertTrue(existing.exists())
        self.assertEqual(
            Dfe.search_count([("company_id", "=", company.id)]), count_before
        )

    def test_dfe_get_or_create_document(self):
        company = self.company
        key = _nfe_access_key("3524015959431500015755001000000006112345678")
        document = company._dfe_get_or_create_document(key, "nfe")
        self.assertEqual(document.access_key, key)
        self.assertEqual(document.vat, "59.594.315/0001-57")
        self.assertEqual(document.serie, key[22:25].lstrip("0") or "0")
        self.assertEqual(document.document_number, key[25:34].lstrip("0") or "0")
        self.assertEqual(company._dfe_get_or_create_document(key, "nfe"), document)
        short = company._dfe_get_or_create_document("abc", "nfe")
        self.assertEqual(short.access_key, "abc")
        self.assertFalse(short.vat)
