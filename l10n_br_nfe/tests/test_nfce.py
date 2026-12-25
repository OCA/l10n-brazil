# Copyright 2023 KMEE (Felipe Zago Rodrigues <felipe.zago@kmee.com.br>)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from unittest import mock
from urllib.parse import parse_qs, urlparse

from erpbrasil.assinatura import misc
from lxml import html

from odoo import Command
from odoo.fields import Datetime
from odoo.tests import tagged

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    AUTORIZADO,
    SITUACAO_EDOC_AUTORIZADA,
    SITUACAO_EDOC_CANCELADA,
    SITUACAO_EDOC_DENEGADA,
    SITUACAO_EDOC_ENVIADA,
    SITUACAO_EDOC_INUTILIZADA,
    SITUACAO_EDOC_REJEITADA,
)

from .mock_utils import nfe_mock
from .test_nfe_serialize import TestNFeExport


@tagged("post_install", "-at_install")
class TestNFCe(TestNFeExport):
    @classmethod
    def setUpClass(cls):
        super().setUpClass(nfe_list=[])

        cls.document_id = cls.env.ref("l10n_br_nfe.demo_nfce_same_state")

        certificate_valid = misc.create_fake_certificate_file(
            valid=True,
            passwd="123456",
            issuer="EMISSOR A TESTE",
            country="BR",
            subject="CERTIFICADO VALIDO TESTE",
        ).decode()
        cls.document_id.company_id.certificate_id = cls.env[
            "certificate.certificate"
        ].create(
            {
                "pkcs12_password": "123456",
                "content": certificate_valid,
                "company_id": cls.document_id.company_id.id,
            }
        )
        cls.document_id.company_id.nfce_csc_token = "DUMMY"
        cls.document_id.company_id.nfce_csc_code = "DUMMY"

        cls.prepare_test_nfe(cls.document_id)

    @nfe_mock({"nfeAutorizacaoLote": "retEnviNFe/autorizada.xml"})
    def test_nfce_success(self):
        self.document_id.action_document_send()

        self.assertEqual(self.document_id.state_edoc, SITUACAO_EDOC_AUTORIZADA)
        self.assertEqual(
            Datetime.to_string(self.document_id.authorization_date),
            "2023-08-07 14:09:08",
        )

        cancel_wizard = (
            self.env["l10n_br_fiscal.document.cancel.wizard"]
            .with_context(
                active_model="l10n_br_fiscal.document", active_id=self.document_id.id
            )
            .create(
                {
                    "document_id": self.document_id.id,
                    "justification": "Era apenas um teste.",
                }
            )
        )
        with nfe_mock({"nfeRecepcaoEvento": "retEnvEvento/nfce_cancelamento.xml"}):
            cancel_wizard.doit()

        self.assertEqual(self.document_id.state_edoc, SITUACAO_EDOC_CANCELADA)
        self.assertIsNotNone(self.document_id.cancel_event_id)
        self.assertEqual(self.document_id.cancel_event_id.state, "done")
        self.assertEqual(self.document_id.cancel_event_id.status_code, "135")
        self.assertEqual(
            self.document_id.cancel_event_id.response,
            "Evento registrado e vinculado a NF-e",
        )
        self.assertEqual(
            Datetime.to_string(self.document_id.cancel_event_id.protocol_date),
            "2023-07-05 19:52:52",
        )

    @nfe_mock({"nfeAutorizacaoLote": "retEnviNFe/rejeitada.xml"})
    def test_nfce_rejeitada(self):
        self.document_id.action_document_send()
        self.assertEqual(self.document_id.state_edoc, SITUACAO_EDOC_REJEITADA)

    @nfe_mock({"nfeAutorizacaoLote": "retEnviNFe/denegada.xml"})
    def test_nfce_denegada(self):
        self.document_id.action_document_send()
        self.assertEqual(self.document_id.state_edoc, SITUACAO_EDOC_DENEGADA)

    @nfe_mock({"nfeAutorizacaoLote": "retEnviNFe/servico_paralizado.xml"})
    def test_nfce_contingencia(self):
        self.document_id.action_document_send()
        self.assertEqual(self.document_id.state_edoc, SITUACAO_EDOC_ENVIADA)
        self.assertEqual(self.document_id.nfe_transmission, "9")
        self.assertIsNotNone(self.document_id.get_nfce_qrcode())

    @nfe_mock({"nfeInutilizacaoNF": "retInutNFe/nfce_inutilizacao.xml"})
    def test_inutilizar(self):
        inutilizar_wizard = (
            self.env["l10n_br_fiscal.invalidate.number.wizard"]
            .with_context(
                active_model="l10n_br_fiscal.document", active_id=self.document_id.id
            )
            .create(
                {
                    "document_id": self.document_id.id,
                    "justification": "Era apenas um teste.",
                }
            )
        )
        inutilizar_wizard.doit()

        self.assertEqual(self.document_id.state_edoc, SITUACAO_EDOC_INUTILIZADA)

    def test_atualiza_status_nfce(self):
        self.document_id._compute_nfe40_dhSaiEnt()
        self.assertFalse(self.document_id.nfe40_dhSaiEnt)

        self.document_id._inverse_nfe40_dhSaiEnt()
        self.assertFalse(self.document_id.nfe40_dhSaiEnt)

        mock_autorizada = mock.MagicMock(spec=["protocolo"])
        mock_autorizada.protocolo.infProt.cStat = AUTORIZADO[0]
        mock_autorizada.protocolo.infProt.xMotivo = "TESTE AUTORIZADO"
        mock_autorizada.protocolo.infProt.dhRecbto = Datetime.now()
        mock_autorizada.processo_xml = b"dummy"
        mock_autorizada.resposta = mock.MagicMock()
        mock_autorizada.webservice = "dummy_service"
        self.document_id._nfe_update_status_and_save_data(mock_autorizada)

        self.assertEqual(self.document_id.state_edoc, SITUACAO_EDOC_AUTORIZADA)
        self.assertEqual(self.document_id.status_code, AUTORIZADO[0])
        self.assertEqual(self.document_id.status_name, "TESTE AUTORIZADO")

    def test_qrcode(self):
        old_document_type = self.document_id.document_type_id
        self.document_id.document_type_id = False

        qr_code = self.document_id.get_nfce_qrcode()
        qr_code_url = self.document_id.get_nfce_qrcode_url()
        self.assertIsNone(qr_code)
        self.assertIsNone(qr_code_url)

        self.document_id.document_type_id = old_document_type
        qr_code = self.document_id.get_nfce_qrcode()
        qr_code_url = self.document_id.get_nfce_qrcode_url()
        self.assertIsNotNone(qr_code)
        self.assertIsNotNone(qr_code_url)

    def test_qrcode_csc_id_without_leading_zeros(self):
        self.document_id.company_id.nfce_csc_token = "000001"
        qr_code = self.document_id.get_nfce_qrcode()
        self.assertEqual(qr_code.split("|")[3], "1")

    def test_danfce_qrcode_image_url(self):
        """The DANFCE QR Code image must use the barcode_type parameter
        expected by the /report/barcode route (web controller)."""
        report = self.env["ir.actions.report"]._get_report_from_name(
            "l10n_br_nfe.report_danfe_nfce"
        )
        data = self.document_id._prepare_nfce_danfe_values()
        content = report._render_qweb_html(
            "l10n_br_nfe.report_danfe_nfce", self.document_id.ids, data=data
        )[0]
        sources = html.fromstring(content).xpath("//img/@src")
        barcode_sources = [src for src in sources if "/report/barcode" in src]
        self.assertEqual(len(barcode_sources), 1)
        params = parse_qs(urlparse(barcode_sources[0]).query)
        self.assertEqual(params.get("barcode_type"), ["QR"])
        self.assertNotIn("type", params)
        # The route signature is barcode(barcode_type, value, **kwargs),
        # so the image is only generated when barcode_type is present.
        # Mock the reportlab drawing: the PNG backend (rl-renderPM or
        # rlPyCairo) is not installed in every CI image.
        with mock.patch(
            "odoo.addons.base.models.ir_actions_report.createBarcodeDrawing"
        ) as create_barcode:
            create_barcode.return_value.asString.return_value = b"\x89PNG"
            image = report.barcode(
                params["barcode_type"][0],
                params["value"][0],
                width=int(params["width"][0]),
                height=int(params["height"][0]),
            )
        self.assertTrue(image.startswith(b"\x89PNG"))
        self.assertEqual(create_barcode.call_args.args[0], "QR")

    def _render_danfce_text(self):
        report = self.env["ir.actions.report"]._get_report_from_name(
            "l10n_br_nfe.report_danfe_nfce"
        )
        data = self.document_id._prepare_nfce_danfe_values()
        content = report._render_qweb_html(
            "l10n_br_nfe.report_danfe_nfce", self.document_id.ids, data=data
        )[0]
        return " ".join(html.fromstring(content).text_content().split())

    def test_danfce_identified_consumer(self):
        """The DANFCE prints the CPF and the name of the recipient."""
        partner = self.document_id.partner_id
        partner.is_anonymous_consumer = False
        partner.vat = "111.444.777-35"
        text = self._render_danfce_text()
        self.assertIn(f"Consumidor - CPF: 111.444.777-35 {partner.legal_name}", text)
        self.assertNotIn("Nao Identificado", text)

    def test_danfce_identified_consumer_cnpj(self):
        partner = self.document_id.partner_id
        partner.is_anonymous_consumer = False
        partner.vat = "11.222.333/0001-81"
        text = self._render_danfce_text()
        self.assertIn("Consumidor - CNPJ: 11.222.333/0001-81", text)

    def test_danfce_anonymous_consumer(self):
        """Without CPF/CNPJ the tag dest is not sent: not identified."""
        partner = self.document_id.partner_id
        partner.is_anonymous_consumer = True
        partner.vat = False
        text = self._render_danfce_text()
        self.assertIn("Consumidor Nao Identificado", text)
        self.assertNotIn("Consumidor - ", text)

    def test_danfce_without_protocol_has_no_authorization_lines(self):
        """Before the transmission there is no protocol: do not print it."""
        self.assertFalse(self.document_id.authorization_protocol)
        text = self._render_danfce_text()
        self.assertNotIn("Protocolo", text)
        self.assertNotIn("Autorizacao", text)

    @nfe_mock({"nfeAutorizacaoLote": "retEnviNFe/autorizada.xml"})
    def test_danfce_authorized_has_protocol_and_authorization_date(self):
        self.env.user.tz = "America/Sao_Paulo"
        self.document_id.action_document_send()
        self.assertEqual(self.document_id.state_edoc, SITUACAO_EDOC_AUTORIZADA)
        protocol = self.document_id.authorization_protocol
        self.assertTrue(protocol)
        authorization_date = Datetime.context_timestamp(
            self.document_id, self.document_id.authorization_date
        ).strftime("%d/%m/%Y %H:%M:%S")
        text = self._render_danfce_text()
        self.assertIn(f"Protocolo: {protocol}", text)
        self.assertIn(f"Autorizacao: {authorization_date}", text)

    @nfe_mock({"nfeAutorizacaoLote": "retEnviNFe/autorizada.xml"})
    def test_prepare_nfce_payment(self):
        amount = self.document_id.amount_financial_total / 2
        self.document_id.nfe40_detPag = [
            Command.clear(),
            Command.create(
                {
                    "nfe40_indPag": "0",
                    "nfe40_tPag": "99",
                    "nfe40_vPag": amount,
                },
            ),
            Command.create(
                {
                    "nfe40_indPag": "0",
                    "nfe40_tPag": "99",
                    "nfe40_vPag": amount,
                },
            ),
        ]

        self.document_id._eletronic_document_send()

        others_pag = self.document_id.nfe40_detPag.filtered(
            lambda p: p.nfe40_tPag == "99"
        )
        self.assertTrue(all(pag.nfe40_xPag == "Outros" for pag in others_pag))

    def test_view_nfce_pdf(self):
        action_pdf = self.document_id.view_pdf()
        report_action = action_pdf["context"]["report_action"]

        self.assertEqual(report_action["report_name"], "l10n_br_nfe.report_danfe_nfce")
        self.assertEqual(report_action["report_type"], "qweb-html")

    def test_prepare_nfce_values_for_pdf(self):
        line_values = self.document_id._prepare_nfce_danfe_line_values()

        line1 = line_values[0]
        self.assertEqual(line1["product_quantity"], 1)
        self.assertEqual(line1["product_unit_value"], 320)
        self.assertEqual(line1["product_unit_total"], 320)

        self.document_id.nfe40_detPag = [
            Command.clear(),
            Command.create(
                {
                    "nfe40_indPag": "1",
                    "nfe40_tPag": "01",
                    "nfe40_vPag": 320,
                },
            ),
        ]

        payment_values = self.document_id._prepare_nfce_danfe_payment_values()
        payment = payment_values[0]

        self.assertEqual(payment["method"], "01 - Dinheiro")
        self.assertEqual(payment["value"], 320)

    def test_nfce_dest_identified_by_document_only(self):
        """The NFC-e consumer goes by CNPJ or CPF, without punctuation, address
        or name, and the first item carries the homologation notice."""
        nfe = self.document_id._serialize([])[0]

        dest = nfe.infNFe.dest
        self.assertEqual(dest.CNPJ, "81493979000189")
        self.assertIsNone(dest.CPF)
        self.assertIsNone(dest.enderDest)
        self.assertIsNone(dest.xNome)
        self.assertEqual(
            nfe.infNFe.det[0].prod.xProd,
            "NOTA FISCAL EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL",
        )

    def test_compute_fiscal_document_fields(self):
        self.document_id.partner_id.is_anonymous_consumer = True
        self.document_id.partner_id.vat = False
        self.document_id.partner_shipping_id = self.document_id.partner_id

        self.document_id._compute_nfe_entrega_data()
        self.assertFalse(self.document_id.nfe40_entrega)

        self.document_id._compute_nfe_dest_data()
        self.assertFalse(self.document_id.nfe40_dest)
