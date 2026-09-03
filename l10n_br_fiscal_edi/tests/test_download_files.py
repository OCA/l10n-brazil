# Copyright 2026 KMEE (Ygor Carvalho <ygor.carvalho@kmee.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests import TransactionCase


class TestDownloadFiles(TransactionCase):
    """Handing the XML and the report of a selection over, unzipped.

    A download of the browser carries one file, so the server answers with the
    list of addresses and the client asks for them one at a time. What is
    tested here is the list: which files enter it, in which order, and what
    happens to the documents of the selection that have no file at all.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.document = cls._create_document()
        cls.xml = cls._create_attachment("nfe.xml")
        cls.sent = cls._create_attachment("sent.xml")
        cls.report = cls._create_attachment("danfe.pdf")
        # The two XML fields are related to the authorization event, so the way
        # to give a document its files is to give it the event.
        cls.document.authorization_event_id = cls._create_event(
            cls.document, cls.sent, cls.xml
        )
        cls.document.file_report_id = cls.report
        cls.empty = cls._create_document()

    @classmethod
    def _create_document(cls):
        return cls.env["l10n_br_fiscal.document"].create(
            {
                "document_type_id": cls.env.ref("l10n_br_fiscal.document_55").id,
                "document_serie_id": cls.env.ref(
                    "l10n_br_fiscal.document_55_serie_1"
                ).id,
                "fiscal_operation_type": "out",
            }
        )

    @classmethod
    def _create_attachment(cls, name):
        return cls.env["ir.attachment"].create({"name": name, "datas": b"MA=="})

    @classmethod
    def _create_event(cls, document, request, response):
        return cls.env["l10n_br_fiscal.event"].create(
            {
                "document_id": document.id,
                "document_type_id": document.document_type_id.id,
                "document_serie_id": document.document_serie_id.id,
                "document_number": "1",
                "company_id": document.company_id.id,
                "file_request_id": request.id,
                "file_response_id": response.id,
            }
        )

    def test_each_button_hands_over_its_own_files(self):
        action = self.document.action_download_xml_and_report()
        self.assertEqual(action["type"], "ir.actions.client")
        self.assertEqual(action["tag"], "l10n_br_fiscal_edi.download_files")
        names = [each["name"] for each in action["params"]["files"]]
        self.assertEqual(names, ["nfe.xml", "danfe.pdf"])
        only_xml = self.document.action_download_xml()["params"]["files"]
        only_report = self.document.action_download_report()["params"]["files"]
        self.assertEqual([each["name"] for each in only_xml], ["nfe.xml"])
        self.assertEqual([each["name"] for each in only_report], ["danfe.pdf"])
        self.assertEqual(
            only_xml[0]["url"],
            f"/web/content/{self.xml.id}/nfe.xml?download=true",
        )

    def test_the_sent_xml_serves_while_authorization_has_not_come(self):
        self.document.authorization_event_id.file_response_id = False
        files = self.document.action_download_xml()["params"]["files"]
        self.assertEqual([each["name"] for each in files], ["sent.xml"])

    def test_a_document_without_a_file_is_named_instead_of_refused(self):
        """A selection of many notes mixes the authorized with the ones in
        typing. Refusing the whole batch because of one is worse than handing
        over what exists and saying what was left out; only a selection with
        no file at all is refused."""
        action = (self.document | self.empty).action_download_xml_and_report()
        self.assertEqual(len(action["params"]["files"]), 2)
        self.assertEqual(action["params"]["skipped"], self.empty.mapped("display_name"))
        with self.assertRaises(UserError):
            self.empty.action_download_xml_and_report()

    def test_an_imported_note_hands_over_the_xml_that_came_with_it(self):
        """A note that came in by import has no authorization event: its file
        arrived as an attachment of the document, and it is the one the
        accountant asks for."""
        imported = self._create_document()
        self.env["ir.attachment"].create(
            {
                "name": "NFe-Importada.xml",
                "datas": b"MA==",
                "mimetype": "application/xml",
                "res_model": imported._name,
                "res_id": imported.id,
            }
        )
        files = imported.action_download_xml()["params"]["files"]
        self.assertEqual([each["name"] for each in files], ["NFe-Importada.xml"])

    def test_a_report_is_printed_only_from_an_xml_and_never_blocks_the_rest(self):
        """A note in typing has no XML to print a report from, and a report
        that fails for one note must not take the files of the others."""
        draft = self._create_document()
        broken = self._create_document()
        broken.authorization_event_id = self._create_event(
            broken,
            self._create_attachment("broken-sent.xml"),
            self._create_attachment("broken.xml"),
        )
        printed = []

        def make_pdf(documents):
            printed.extend(documents.ids)
            raise RuntimeError("The report needs the authorization protocol.")

        model = self.registry["l10n_br_fiscal.document"]
        with patch.object(model, "make_pdf", make_pdf):
            action = (self.document | draft | broken).action_download_xml_and_report()

        names = [each["name"] for each in action["params"]["files"]]
        self.assertEqual(names, ["nfe.xml", "danfe.pdf", "broken.xml"])
        self.assertEqual(printed, broken.ids)
        self.assertEqual(
            action["params"]["skipped"], (draft | broken).mapped("display_name")
        )
