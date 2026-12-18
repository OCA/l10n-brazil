# Copyright 2026 Engenere (<https://engenere.one>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import base64

from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools.translate import code_translations


@tagged("post_install", "-at_install")
class TestDfeHistory(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.document = cls.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": "35200159594315000157550010000000012062777161",
                "company_id": cls.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
            }
        )

    def _history_bodies(self):
        return self.document.message_ids.mapped("body")

    def _create_payload(self, document_type, **kwargs):
        return self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "dfe_document_id": self.document.id,
                "access_key": self.document.access_key,
                "company_id": self.company.id,
                "document_type_dfe": document_type,
                "fiscal_type": "nfe",
                **kwargs,
            }
        )

    def test_capture_history_and_metadata_update(self):
        self.assertIn("Document captured", self._history_bodies()[-1])
        self.assertIn("Source: SEFAZ (NF-e)", self._history_bodies()[-1])

        self.document._update_metadata({"emitter": "Supplier A"})
        count = len(self.document.message_ids)
        self.assertIn("Document metadata updated", self._history_bodies()[0])
        self.assertIn("Emitter", self._history_bodies()[0])

        self.document._update_metadata({"emitter": "Supplier A"})
        self.assertEqual(len(self.document.message_ids), count)

    def test_payload_history_and_official_cancellation(self):
        self._create_payload("summary", nsu="123")
        self.assertIn("Document summary received", self._history_bodies()[0])
        self.assertIn("NSU: 123", self._history_bodies()[0])
        summary = self.document.dfe_ids[:1]
        summary.schema_type = "resNFe"
        summary.create_xml_attachment(b"<resNFe/>")

        complete = self._create_payload("complete", schema_type="procNFe")
        complete.create_xml_attachment(b"<nfe/>")
        attachment = complete.attachment_id
        self.assertIn("Complete XML received", self._history_bodies()[0])
        self.assertIn("Schema: procNFe", self._history_bodies()[0])

        event = self._create_payload(
            "event", schema_type="procEventoNFe", event_type_dfe="110111"
        )
        event.create_xml_attachment(b"<event/>")
        self.document.document_state = "3"
        event_bodies = [
            body for body in self._history_bodies() if "Official event received" in body
        ]
        self.assertEqual(len(event_bodies), 1)
        self.assertIn("110111", event_bodies[0])
        self.assertIn("officially cancelled", self._history_bodies()[0])
        self.assertIn("Source: SEFAZ (NF-e)", self._history_bodies()[0])
        old_label = self.document._dfe_history_state_label("1")
        new_label = self.document.document_state_label
        self.assertIn(f"State: {old_label} → {new_label}", self._history_bodies()[0])

        count = len(self.document.message_ids)
        self.document.document_state = "3"
        self.assertEqual(len(self.document.message_ids), count)
        self.assertEqual(complete.attachment_id, attachment)
        self.assertEqual(
            base64.b64decode(attachment.with_context(bin_size=False).datas),
            b"<nfe/>",
        )
        self.assertTrue(event.attachment_id)
        self.assertTrue(summary.attachment_id)
        self.assertEqual(len(self.document.dfe_ids), 3)

    def test_import_history_is_logged_for_a_matching_fiscal_document(self):
        fiscal_document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "document_key": self.document.access_key,
                "imported_document": True,
            }
        )
        body = self._history_bodies()[0]
        self.assertIn("Document imported into the fiscal system", body)
        self.assertIn('data-oe-model="l10n_br_fiscal.document"', body)
        self.assertIn(f'data-oe-id="{fiscal_document.id}"', body)

        count = len(self.document.message_ids)
        fiscal_document.write({"imported_document": True})
        self.assertEqual(len(self.document.message_ids), count)

        other_document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": self.document.access_key,
                "company_id": self.env.ref("l10n_br_base.empresa_simples_nacional").id,
                "fiscal_type": "nfe",
            }
        )
        self.assertFalse(other_document._dfe_import_already_logged(fiscal_document))

    def test_import_history_follows_a_key_assigned_after_capture(self):
        fiscal_document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "imported_document": True,
            }
        )
        self.assertFalse(self.document._dfe_import_already_logged(fiscal_document))

        fiscal_document.document_key = self.document.access_key
        self.assertTrue(self.document._dfe_import_already_logged(fiscal_document))
        self.assertIn("Document imported", self._history_bodies()[0])

    def test_portuguese_import_history_is_not_repeated(self):
        self.env["res.lang"]._activate_lang("pt_BR")
        cache_key = ("l10n_br_fiscal_dfe", "pt_BR")
        translations = dict(code_translations.get_python_translations(*cache_key))
        translations["Document imported into the fiscal system."] = (
            "Documento importado no sistema fiscal."
        )
        code_translations.python_translations[cache_key] = translations
        self.addCleanup(code_translations.python_translations.pop, cache_key, None)
        fiscal_document = (
            self.env["l10n_br_fiscal.document"]
            .with_context(lang="pt_BR")
            .create(
                {
                    "company_id": self.company.id,
                    "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                    "partner_id": self.env.ref(
                        "l10n_br_base.res_partner_cliente1_sp"
                    ).id,
                    "document_key": self.document.access_key,
                    "imported_document": True,
                }
            )
        )
        body = self.document.with_context(lang="pt_BR").message_ids[0].body
        self.assertIn("Documento importado no sistema fiscal.", body)
        self.assertIn(f'data-oe-id="{fiscal_document.id}"', body)
        count = len(self.document.message_ids)
        fiscal_document.with_context(lang="pt_BR").write({"imported_document": True})
        self.assertEqual(len(self.document.message_ids), count)

    def test_capture_logs_an_import_that_happened_before_the_inbox(self):
        access_key = self.document.access_key
        self.document.unlink()
        fiscal_document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_SE").id,
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "document_key": access_key,
                "imported_document": True,
            }
        )
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": access_key,
                "company_id": self.company.id,
                "fiscal_type": "nfse",
            }
        )
        self.assertTrue(inbox._dfe_import_already_logged(fiscal_document))
        self.assertIn("Source: ADN (NFS-e)", inbox.message_ids[0].body)
        self.assertIn("Document captured", inbox.message_ids[1].body)

    def test_history_values_are_escaped(self):
        self.document._update_metadata({"emitter": "<script>alert(1)</script>"})
        body = self._history_bodies()[0]
        self.assertNotIn("<script>", body)

    def test_metadata_change_keeps_the_original_document_xml(self):
        complete = self._create_payload("complete", schema_type="procNFe")
        complete.create_xml_attachment(b"<nfe/>")
        attachment = complete.attachment_id
        count = len(self.document.message_ids)

        self.document._update_metadata({"emitter": "Updated supplier"}, True)
        self.assertEqual(complete.attachment_id, attachment)
        self.assertIn("Document metadata updated", self._history_bodies()[0])

        self.document._update_metadata({"emitter": "Updated supplier"}, True)
        self.assertEqual(len(self.document.message_ids), count + 1)

    def test_chatter_is_exposed_on_the_form(self):
        arch = self.env.ref(
            "l10n_br_fiscal_dfe.l10n_br_fiscal_dfe_document_form"
        ).arch_db
        self.assertIn("<chatter", arch)
