# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import gzip
import logging
import string
from types import SimpleNamespace
from unittest import mock

from nfelib.nfe.ws.edoc_legacy import CTeAdapter as EdocCTe

from odoo.exceptions import UserError
from odoo.tests import tagged

from odoo.addons.l10n_br_cte.models.document import CTe
from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    SITUACAO_EDOC_AUTORIZADA,
    SITUACAO_EDOC_CANCELADA,
    SITUACAO_EDOC_REJEITADA,
)

from .test_cte_serialize import TestCTeSerialize

_logger = logging.getLogger(__name__)


def _fake_event_process(cte, cstat, motive):
    """Build an object shaped like the response of enviar_lote_evento."""
    return SimpleNamespace(
        envio_xml="<envEvento/>",
        resposta=SimpleNamespace(
            infEvento=SimpleNamespace(
                cStat=cstat,
                xMotivo=motive,
                chCTe=cte.document_key,
                dhRegEvento="2026-07-09T10:00:00-03:00",
                nProt="135260000000002",
            )
        ),
        retorno=SimpleNamespace(content=b"<retEvento/>"),
    )


def _fake_process(cte_status, motive, webservice="cteRecepcaoSinc"):
    """Build an object shaped like erpbrasil.edoc.cte's response, as consumed
    by CTe._eletronic_document_send / update_status_cte."""
    inf_prot = SimpleNamespace(
        cStat=cte_status,
        xMotivo=motive,
        nProt="135260000000001",
        chCTe="",
        dhRecbto="2026-07-09T10:00:00-03:00",
    )
    return SimpleNamespace(
        webservice=webservice,
        envio_xml=b"",
        processo_xml=b"<cteProc/>",
        protocolo=SimpleNamespace(infProt=inf_prot),
        resposta=SimpleNamespace(cStat=cte_status, xMotivo=motive),
    )


@tagged("post_install", "-at_install")
class TestCTeWebServices(TestCTeSerialize):
    @classmethod
    def setUpClass(cls):
        super().setUpClass(
            cte_list=[
                {"record_ref": "l10n_br_cte.demo_cte_lc_modal_rodoviario"},
            ]
        )
        cls.cte = cls.cte_list[0]["cte"]

    def test_edoc_processor_returns_cte(self):
        """_edoc_processor builds a real erpbrasil CT-e processor for the record."""
        processor = self.cte._edoc_processor()
        self.assertIsInstance(processor, EdocCTe)
        self.assertEqual(str(processor.versao), self.cte.cte_version)
        self.assertEqual(str(processor.ambiente), self.cte.cte_environment)

    def test_document_send_authorized(self):
        """A SEFAZ authorization (cStat 100) drives the document to AUTORIZADA."""
        with mock.patch.object(
            EdocCTe,
            "processar_documento",
            side_effect=lambda *a, **k: iter(
                [_fake_process("100", "Autorizado o uso do CT-e")]
            ),
        ), mock.patch.object(CTe, "_cte_response_add_proc"):
            self.cte.action_document_send()
        self.assertEqual(self.cte.state_edoc, SITUACAO_EDOC_AUTORIZADA)
        self.assertEqual(self.cte.status_code, "100")

    def test_document_send_rejected(self):
        """A SEFAZ rejection (cStat 999) drives the document to REJEITADA."""
        with mock.patch.object(
            EdocCTe,
            "processar_documento",
            side_effect=lambda *a, **k: iter(
                [_fake_process("999", "Rejeicao: erro de schema")]
            ),
        ):
            self.cte.action_document_send()
        self.assertEqual(self.cte.state_edoc, SITUACAO_EDOC_REJEITADA)
        self.assertEqual(self.cte.status_code, "999")

    def test_export_builds_qrcode(self):
        """The export fills infCTeSupl with the SEFAZ QR Code of the CT-e key."""
        self.assertTrue(self.cte.document_key)
        supplement = self.cte.cte40_infCTeSupl
        self.assertTrue(supplement)
        self.assertIn(f"chCTe={self.cte.document_key}", supplement.qrcode)
        self.assertIn(f"tpAmb={self.cte.cte_environment}", supplement.qrcode)
        xml = self.cte.send_file_id.datas
        self.assertIn(b"qrCodCTe", base64.b64decode(xml))

    def test_export_signs_xml(self):
        """The export signs the infCte and validates the signed XML."""
        with mock.patch.object(
            EdocCTe, "assina_raiz", autospec=True, side_effect=EdocCTe.assina_raiz
        ) as assina, mock.patch.object(CTe, "_validate_xml") as validate:
            self.cte._document_export()
        assina.assert_called_once()
        edoc = assina.call_args.args[1]
        self.assertEqual(assina.call_args.args[2], edoc.infCte.Id)
        signed_xml = validate.call_args.args[0]
        self.assertIn("Signature", signed_xml)

    def test_toma4_identification(self):
        """The "Outros" service taker is identified by partner_id."""
        self.cte.service_provider = "4"
        with mock.patch.object(CTe, "_validate_xml"):
            self.cte._document_export()
        xml = base64.b64decode(self.cte.send_file_id.datas).decode()
        toma4 = xml.split("<toma4>")[1].split("</toma4>")[0]
        partner = self.cte.partner_id
        self.assertIn(
            "<CNPJ>%s</CNPJ>"
            % partner.cnpj_cpf.translate(str.maketrans("", "", string.punctuation)),
            toma4,
        )
        self.assertIn("<xNome>", toma4)
        self.assertIn("<enderToma>", toma4)
        self.assertNotIn("<toma3>", xml)

    def test_certificate_required(self):
        """Without a certificate the processor refuses to be built."""
        company = self.cte.company_id
        company.write({"certificate_nfe_id": False, "certificate_ecnpj_id": False})
        company.invalidate_recordset(["certificate"])
        with self.assertRaises(UserError):
            self.cte._edoc_processor()

    def test_ecnpj_certificate_accepted(self):
        """An e-CNPJ certificate alone is enough to transmit the CT-e."""
        company = self.cte.company_id
        ecnpj = company.certificate_nfe_id.copy({"type": "e-cnpj"})
        company.write({"certificate_nfe_id": False, "certificate_ecnpj_id": ecnpj.id})
        company.invalidate_recordset(["certificate"])
        self.assertTrue(self.cte._edoc_processor())

    def test_cancel_authorized(self):
        """A CT-e cancellation event (cStat 135) cancels the document."""
        self.cte.write(
            {
                "authorization_protocol": "135260000000001",
                "cancel_reason": "Cancelamento de teste do CT-e",
            }
        )
        with mock.patch.object(
            EdocCTe, "cancela_documento", return_value=mock.sentinel.evento
        ) as cancel, mock.patch.object(
            EdocCTe,
            "enviar_lote_evento",
            return_value=_fake_event_process(self.cte, "135", "Evento registrado"),
        ):
            self.cte._cte_cancel()
        cancel.assert_called_once()
        self.assertEqual(self.cte.state_edoc, SITUACAO_EDOC_CANCELADA)
        self.assertEqual(self.cte.cancel_event_id.status_code, "135")

    def test_cancel_rejected(self):
        """A refused cancellation raises instead of cancelling the document."""
        self.cte.write(
            {
                "authorization_protocol": "135260000000001",
                "cancel_reason": "Cancelamento de teste do CT-e",
            }
        )
        with mock.patch.object(
            EdocCTe, "cancela_documento", return_value=mock.sentinel.evento
        ), mock.patch.object(
            EdocCTe,
            "enviar_lote_evento",
            return_value=_fake_event_process(self.cte, "999", "Rejeicao"),
        ), self.assertRaises(UserError):
            self.cte._cte_cancel()
        self.assertNotEqual(self.cte.state_edoc, SITUACAO_EDOC_CANCELADA)

    def test_correction_letter(self):
        """A correction letter (cStat 135) is registered as a done event."""
        self.cte.authorization_protocol = "135260000000001"
        with mock.patch.object(
            EdocCTe, "carta_correcao", return_value=mock.sentinel.evento
        ) as correction, mock.patch.object(
            EdocCTe,
            "enviar_lote_evento",
            return_value=_fake_event_process(self.cte, "135", "Evento registrado"),
        ):
            self.cte._cte_correction("Correcao de teste do CT-e")
        self.assertEqual(correction.call_args.kwargs["sequencia"], "1")
        event = self.cte.event_ids.filtered(lambda e: e.type == "14")
        self.assertEqual(event.state, "done")
        self.assertEqual(event.status_code, "135")

    def test_send_posts_signed_xml(self):
        """The real send path signs the xsdata CT-e before posting it."""
        with mock.patch.object(EdocCTe, "_post") as post:
            self.cte._edoc_processor().envia_documento(self.cte.serialize()[0])
        posted = gzip.decompress(base64.b64decode(post.call_args.kwargs["raiz"]))
        self.assertIn(b"Signature", posted)
        self.assertIn(self.cte.document_key.encode(), posted)
