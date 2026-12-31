# Copyright 2023 - TODAY, Kaynnan Lemes <kaynnan.lemes@escodoo.com.br>
# Copyright 2023 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import base64
import json
import os
from collections import namedtuple
from datetime import datetime
from unittest.mock import MagicMock, patch

from requests import HTTPError

from odoo.exceptions import UserError
from odoo.tests import common

# Importing constants for Brazilian fiscal documents
from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    MODELO_FISCAL_NFE,
    MODELO_FISCAL_NFSE,
    PROCESSADOR_OCA,
    SITUACAO_EDOC_A_ENVIAR,
    SITUACAO_EDOC_CANCELADA,
    SITUACAO_EDOC_ENVIADA,
    SITUACAO_EDOC_REJEITADA,
)
from odoo.addons.l10n_br_nfse.models.document import filter_processador_edoc_nfse

# Importing necessary models and functions for NFSe processing
from ... import l10n_br_nfse_focus
from ..models.constants import API_ENDPOINT, NFSE_URL
from ..models.document import Document
from ..models.helpers import (
    concat_lines_discriminacao,
    filter_focusnfe,
    filter_focusnfe_municipal,
    filter_focusnfe_nacional,
)

# Mock path for testing purposes
MOCK_PATH = "odoo.addons.l10n_br_nfse_focus"

# Payload for testing NFSe (Nota Fiscal de Serviços Eletrônica) operations
PAYLOAD = []
PAYLOAD.append(
    {
        "rps": {
            "cnpj": "12345678901234",
            "inscricao_municipal": "12345",
            "id": "rps132",
            "numero": "132",
            "serie": "2",
            "tipo": "1",
            "data_emissao": "2024-02-20T17:01:47",
            "date_in_out": "2024-02-20T17:01:57",
            "natureza_operacao": "1",
            "regime_especial_tributacao": "1",
            "optante_simples_nacional": "1",
            "incentivador_cultural": "2",
            "status": "1",
            "rps_substitiuido": False,
            "intermediario_servico": False,
            "codigo_obra": "",
            "art": "",
            "carga_tributaria": 0.0,
            "total_recebido": 100.0,
            "carga_tributaria_estimada": 0.0,
        }
    },
)
PAYLOAD.append(
    {
        "service": {
            "valor_servicos": 100.0,
            "valor_deducoes": 0.0,
            "valor_pis": 0.65,
            "valor_pis_retido": 0.65,
            "valor_cofins": 3.0,
            "valor_cofins_retido": 3.0,
            "valor_inss": 0.0,
            "valor_inss_retido": 0.0,
            "valor_ir": 1.5,
            "valor_ir_retido": 1.5,
            "valor_csll": 1.0,
            "valor_csll_retido": 1.0,
            "iss_retido": "1",
            "valor_iss": 0.0,
            "valor_iss_retido": 4.0,
            "outras_retencoes": 0.0,
            "base_calculo": 100.0,
            "aliquota": 4.0,
            "valor_liquido_nfse": 89.85,
            "item_lista_servico": "1712",
            "codigo_tributacao_municipio": "171202211",
            "municipio_prestacao_servico": "",
            "discriminacao": "[ODOO_DEV] Customized Odoo Development",
            "codigo_cnae": False,
            "valor_desconto_incondicionado": 0.0,
            "codigo_municipio": "3505708",
        }
    }
)
PAYLOAD.append(
    {
        "recipient": {
            "cnpj": "07504505000132",
            "cpf": False,
            "email": "contato@focusnfe.com.br",
            "inscricao_municipal": False,
            "inscricao_estadual": False,
            "razao_social": "Acras Tecnologia da Informação LTDA",
            "endereco": "Rua Dias da Rocha Filho",
            "numero": "999",
            "bairro": "Alto da XV",
            "codigo_municipio": "4106902",
            "descricao_municipio": "São José dos Pinhais",
            "uf": "PR",
            "municipio": "Curitiba",
            "cep": "83050580",
            "complemento": "Prédio 04 - Sala 34C",
        }
    }
)

# Reference for testing payload
PAYLOAD_REF = "rps132"


class MockResponse:
    """Mock response class for simulating HTTP responses in tests."""

    def __init__(self, status_code, json_data):
        self.status_code = status_code
        self._json_data = json_data

    def json(self):
        """Returns JSON data."""
        return self._json_data

    @property
    def text(self):
        """Returns text representation of JSON data."""
        return str(self._json_data)

    def raise_for_status(self):
        """Raises HTTPError for status codes 400-599."""
        if 400 <= self.status_code < 600:
            raise HTTPError(f"{self.status_code} HTTP error")


class TestL10nBrNfseFocus(common.TransactionCase):
    """Test class for Brazilian NFSe Focus integration."""

    @classmethod
    def setUpClass(cls):
        """Sets up test environment."""
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.tpAmb = "2"  # Environment type: 1 for production, 2 for test
        cls.token = "123456789"  # Example token for authentication
        cls.company = cls.env.ref("base.main_company")  # Reference to main company
        cls.company.focusnfe_homologation_token = cls.token  # Setting company token
        cls.company.provedor_nfse = "focusnfe"  # Setting NFSe provider to focusnfe
        cls.nfse_demo = cls.env.ref(
            "l10n_br_fiscal.demo_nfse_same_state"
        )  # NFSe demo document
        cls.nfse_demo.document_number = "0001"  # Setting document number
        cls.nfse_demo.rps_number = "0002"  # Setting RPS number
        cls.nfse_focus = cls.env["focusnfe.nfse"]  # NFSe processing model

    def test_filter_processador_edoc_nfse(self):
        """Tests filtering of NFSe documents for OCA processor."""
        record = self.nfse_demo
        record.processador_edoc = PROCESSADOR_OCA  # Setting document processor to OCA
        record.document_type_id.code = (
            MODELO_FISCAL_NFSE  # Setting document type to NFSe
        )

        result = filter_processador_edoc_nfse(record)  # Applying filter

        self.assertEqual(
            record.processador_edoc, PROCESSADOR_OCA
        )  # Asserting processor is OCA
        self.assertIn(
            record.document_type_id.code, MODELO_FISCAL_NFSE
        )  # Asserting document type is NFSe
        self.assertEqual(result, True)  # Asserting filter result is True

        record.processador_edoc = None  # Resetting document processor
        # Setting document type to NFe
        record.document_type_id.code = MODELO_FISCAL_NFE

        result = filter_processador_edoc_nfse(record)  # Applying filter again

        self.assertNotEqual(
            record.processador_edoc, PROCESSADOR_OCA
        )  # Asserting processor is not OCA
        self.assertNotIn(
            record.document_type_id.code, MODELO_FISCAL_NFSE
        )  # Asserting document type is not NFSe
        self.assertEqual(result, False)  # Asserting filter result is False

    def test_filter_focusnfe(self):
        """Tests setting of NFSe provider to focusnfe for a document."""
        record = self.nfse_demo
        filter_focusnfe(record)  # Applying filter

        self.assertEqual(
            record.company_id.provedor_nfse, "focusnfe"
        )  # Asserting provider is set to focusnfe

    @patch("odoo.addons.l10n_br_nfse_focus.models.base.requests.request")
    def test_processar_documento(self, mock_post):
        """Tests document processing with mocked POST request."""
        mock_post.return_value.status_code = 200  # Simulating successful POST request
        mock_post.return_value.json.return_value = {
            "status": "simulado"
        }  # Mocking JSON response

        result = self.nfse_focus.process_focus_nfse_document(
            PAYLOAD, PAYLOAD_REF, self.company, self.tpAmb
        )  # Processing document

        self.assertEqual(result.status_code, 200)  # Asserting successful status code
        self.assertEqual(
            result.json(), {"status": "simulado"}
        )  # Asserting expected JSON response

    @patch("odoo.addons.l10n_br_nfse_focus.models.base.requests.request")
    def test_make_focus_nfse_http_request_generic(self, mock_request):
        """
        Tests generic HTTP request for Focus NFSe operations with mocked responses.
        """
        # Configuring mock to simulate different HTTP responses based on the method
        mock_request.side_effect = (
            lambda method, url, data, params, auth: mock_response_based_on_method(
                method, data
            )
        )

        # Auxiliary function to simulate responses based on the HTTP method
        def mock_response_based_on_method(method, data):
            if method == "POST":
                return MockResponse(
                    200, {"status": "success"}
                )  # Mocking success for POST
            elif method == "GET":
                return MockResponse(
                    200, {"status": "success", "data": {"nfse_info": "…"}}
                )  # Mocking success with data for GET
            elif method == "DELETE":
                return MockResponse(
                    204, {"status": "success"}
                )  # Mocking success for DELETE
            else:
                return MockResponse(
                    500, "Internal server error"
                )  # Mocking server error for other methods

        # Testing POST method
        URL = (
            NFSE_URL[self.tpAmb] + API_ENDPOINT["envio"]
        )  # Constructing URL for sending NFSe
        result_post = self.nfse_focus._make_focus_nfse_http_request(
            "POST", URL, self.token, PAYLOAD, PAYLOAD_REF
        )  # Making POST request
        self.assertEqual(result_post.status_code, 200)  # Asserting status code 200
        self.assertEqual(
            result_post.json(), {"status": "success"}
        )  # Asserting JSON response

        # Testing GET method
        URL = (
            NFSE_URL[self.tpAmb] + API_ENDPOINT["status"]
        )  # Constructing URL for checking status
        result_get = self.nfse_focus._make_focus_nfse_http_request(
            "GET", URL, self.token, PAYLOAD, PAYLOAD_REF
        )  # Making GET request
        self.assertEqual(result_get.status_code, 200)  # Asserting status code 200
        self.assertEqual(
            result_get.json(), {"status": "success", "data": {"nfse_info": "…"}}
        )  # Asserting JSON response with data

        # Testing DELETE method
        URL = (
            NFSE_URL[self.tpAmb] + API_ENDPOINT["cancelamento"]
        )  # Constructing URL for cancellation
        result_delete = self.nfse_focus._make_focus_nfse_http_request(
            "DELETE", URL, self.token, PAYLOAD, PAYLOAD_REF
        )  # Making DELETE request
        self.assertEqual(result_delete.status_code, 204)  # Asserting status code 204
        self.assertEqual(
            result_delete.json(), {"status": "success"}
        )  # Asserting JSON response

    @patch("odoo.addons.l10n_br_nfse_focus.models.base.requests.request")
    def test_consulta_nfse_rps(self, mock_get):
        """Tests NFSe query by RPS with mocked GET request."""
        mock_get.return_value.status_code = 200  # Simulating successful GET request
        mock_get.return_value.json.return_value = {
            "status": "success",
            "data": {"nfse_info": "…"},
        }  # Mocking JSON response

        result = self.nfse_focus.query_focus_nfse_by_rps(
            PAYLOAD_REF, 0, self.company, self.tpAmb
        )  # Querying NFSe by RPS

        self.assertEqual(result.status_code, 200)  # Asserting successful status code
        self.assertEqual(
            result.json(), {"status": "success", "data": {"nfse_info": "…"}}
        )  # Asserting expected JSON response

    @patch("odoo.addons.l10n_br_nfse_focus.models.base.requests.request")
    def test_cancela_documento(self, mock_delete):
        """Tests document cancellation with mocked DELETE request."""
        mock_delete.return_value.status_code = (
            204  # Simulating successful DELETE request
        )
        result = self.nfse_focus.cancel_focus_nfse_document(
            PAYLOAD_REF, "Teste de cancelamento", self.company, self.tpAmb
        )  # Cancelling document

        self.assertEqual(result.status_code, 204)  # Asserting status code 204

    @patch("odoo.addons.l10n_br_nfse_focus.models.base.requests.request")
    def test_make_focus_nfse_http_request_422(self, mock_request):
        """Tests handling of HTTP 422 with Focus NFSe error message."""
        mock_request.return_value.status_code = 422
        mock_request.return_value.json.return_value = {
            "mensagem": "CNPJ do emitente não autorizado."
        }

        with self.assertRaises(UserError) as e:
            self.nfse_focus._make_focus_nfse_http_request(
                "POST", "https://api.focusnfe.com.br/v2/nfse", self.token, PAYLOAD
            )
        self.assertIn(
            "Error communicating with NFSe service: CNPJ do emitente não autorizado.",
            str(e.exception),
        )

    @patch("odoo.addons.l10n_br_nfse_focus.models.base.requests.request")
    def test_make_focus_nfse_http_request_422_xsd_validation(self, mock_request):
        """Tests that raw XSD validation errors are formatted for the user."""
        mock_request.return_value.status_code = 422
        mock_request.return_value.json.return_value = {
            "mensagem": (
                "42:0: ERROR: Element "
                "'{http://www.sped.fazenda.gov.br/nfse}xDescServ': "
                "This element is not expected. Expected is "
                "( {http://www.sped.fazenda.gov.br/nfse}cTribNac ). "
                "-- xpath: /DPS/infDPS/serv/cServ/xDescServ\n"
                "74:0: ERROR: Element "
                "'{http://www.sped.fazenda.gov.br/nfse}IBSCBS': "
                "Missing child element(s). "
                "-- xpath: /DPS/infDPS/IBSCBS"
            )
        }

        with self.assertRaises(UserError) as e:
            self.nfse_focus._make_focus_nfse_http_request(
                "POST", "https://api.focusnfe.com.br/v2/nfse", self.token, PAYLOAD
            )

        message = str(e.exception)
        self.assertIn(
            "Error: Element '{http://www.sped.fazenda.gov.br/nfse}xDescServ': "
            "This element is not expected. Expected is "
            "( {http://www.sped.fazenda.gov.br/nfse}cTribNac ).",
            message,
        )
        self.assertIn("Field: /DPS/infDPS/serv/cServ/xDescServ", message)
        self.assertIn(
            "Error: Element '{http://www.sped.fazenda.gov.br/nfse}IBSCBS': "
            "Missing child element(s).",
            message,
        )
        self.assertIn("Field: /DPS/infDPS/IBSCBS", message)

    def test_format_focus_nfse_message_fallback(self):
        """Tests that a plain message is returned unchanged."""
        raw = "CNPJ do emitente não autorizado."
        self.assertEqual(
            self.nfse_focus._format_focus_nfse_message(raw),
            raw,
        )

    def test_format_focus_nfse_message_single_line_with_xpath(self):
        """Tests formatting of a single XSD error line with xpath."""
        raw = (
            "42:0: ERROR: Element 'xDescServ': This element is not expected. "
            "-- xpath: /DPS/infDPS/serv/cServ/xDescServ"
        )
        formatted = self.nfse_focus._format_focus_nfse_message(raw)
        self.assertEqual(
            formatted,
            "Error: Element 'xDescServ': This element is not expected.\n"
            "Field: /DPS/infDPS/serv/cServ/xDescServ",
        )

    def test_format_focus_nfse_message_multiple_lines(self):
        """Tests formatting of multiple XSD error lines."""
        raw = (
            "42:0: ERROR: Primeiro erro. -- xpath: /DPS/a\n"
            "74:0: ERROR: Segundo erro sem xpath."
        )
        formatted = self.nfse_focus._format_focus_nfse_message(raw)
        self.assertEqual(
            formatted,
            "Error: Primeiro erro.\nField: /DPS/a\n\nError: Segundo erro sem xpath.",
        )

    def test_make_focus_nfse_pdf(self):
        """Tests generation of NFSe PDF."""
        record = self.nfse_demo
        record.processador_edoc = PROCESSADOR_OCA  # Setting document processor to OCA
        record.document_type_id.code = (
            MODELO_FISCAL_NFSE  # Setting document type to NFSe
        )

        # Reading PDF example for testing
        pdf_path = os.path.join(
            l10n_br_nfse_focus.__path__[0], "tests", "nfse", "pdf_example.pdf"
        )

        with open(pdf_path, "rb") as file:
            content = file.read()  # Reading PDF content

        record.make_focus_nfse_pdf(content)  # Generating NFSe PDF

        self.assertTrue(record.document_number)  # Asserting document number is set
        self.assertEqual(
            record.file_report_id.name, "NFS-e-" + record.document_number + ".pdf"
        )  # Asserting file name
        self.assertEqual(
            record.file_report_id.res_model, record._name
        )  # Asserting model name
        # Asserting record ID
        self.assertEqual(record.file_report_id.res_id, record.id)
        self.assertEqual(
            record.file_report_id.mimetype, "application/pdf"
        )  # Asserting MIME type
        self.assertEqual(record.file_report_id.type, "binary")  # Asserting file type

        # Testing with no document number
        record.document_number = None
        record.make_focus_nfse_pdf(content)  # Generating NFSe PDF again

        self.assertFalse(record.document_number)  # Asserting no document number
        self.assertEqual(
            record.file_report_id.name, "RPS-" + record.rps_number + ".pdf"
        )  # Asserting file name for RPS

        # Testing with non-filtered conditions
        record.processador_edoc = ""
        # Setting document type to NFe
        record.document_type_id.code = MODELO_FISCAL_NFE

        with open(pdf_path, "rb") as file:
            content = file.read()  # Reading PDF content again

        with patch(
            "odoo.addons.l10n_br_nfse.models.document.Document.make_pdf"
        ) as mock_super_make_pdf:
            record.make_focus_nfse_pdf(content)  # Attempting to generate PDF

        # Asserting superclass method called once
        mock_super_make_pdf.assert_called_once()

    def test_serialize(self):
        """Tests serialization of document data."""
        doc = self.nfse_demo
        edocs = []
        with patch.object(Document, "_serialize", return_value=edocs) as mock_serialize:
            result = doc._serialize(edocs)  # Serializing document data

        mock_serialize.assert_called_once_with(edocs)  # Asserting method called once
        self.assertEqual(result, edocs)  # Asserting serialization result

    def test_document_export(self):
        """Tests export of document data."""

        # Testing with non-filtered conditions
        record = self.nfse_demo
        record.processador_edoc = PROCESSADOR_OCA
        record.company_id.provedor_nfse = None

        record.action_document_confirm()

        self.assertFalse(record.company_id.provedor_nfse)

        self.assertEqual(record.state, SITUACAO_EDOC_A_ENVIAR)

        # Testing with filtered conditions
        record = self.nfse_demo
        record.company_id.provedor_nfse = "focusnfe"

        record._document_export()

        self.assertTrue(record.company_id.provedor_nfse)

        self.assertTrue(record.authorization_event_id)

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_municipal.FocusnfeNfse.query_focus_nfse_by_rps"
    )
    def test_document_status(self, mock_query):
        """Tests querying document status."""
        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA  # Setting processor to OCA
        document.document_type_id.code = (
            MODELO_FISCAL_NFSE  # Setting document type to NFSe
        )
        document.document_date = datetime.strptime(
            "2024-01-01T05:10:12", "%Y-%m-%dT%H:%M:%S"
        )  # Setting document date
        document.date_in_out = datetime.strptime(
            "2024-01-01T05:10:12", "%Y-%m-%dT%H:%M:%S"
        )  # Setting date in/out

        # Simulating response: Unable to retrieve the document status.
        result = document._document_status()  # Querying document status

        self.assertEqual(
            result, "Unable to retrieve the document status."
        )  # Asserting result message

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.base.FocusnfeNfseBase._make_focus_nfse_http_request"  # noqa: B950
    )
    def test_cancel_document_focus_with_error(self, mock_request):
        """Tests document cancellation with simulated error."""
        # Configuring mock to raise a UserError in response to a simulated
        # HTTP 400 error
        mock_request.side_effect = UserError(
            "Error communicating with NFSe service: 400 Bad Request"
        )

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA  # Setting processor to OCA
        document.document_type_id.code = (
            MODELO_FISCAL_NFSE  # Setting document type to NFSe
        )
        document.company_id.provedor_nfse = "focusnfe"  # Setting provider
        document.company_id.focusnfe_nfse_type = "nfse"  # Setting to municipal
        document.document_date = datetime.strptime(
            "2024-01-01T05:10:12", "%Y-%m-%dT%H:%M:%S"
        )  # Setting document date
        document.date_in_out = datetime.strptime(
            "2024-01-01T05:10:12", "%Y-%m-%dT%H:%M:%S"
        )  # Setting date in/out
        document.cancel_reason = "Teste de cancelamento"

        with self.assertRaises(UserError) as context:
            document.cancel_document_focus()  # Attempting to cancel document

        # Checking if the expected error message is in the raised exception
        self.assertIn(
            "Error communicating with NFSe service: 400 Bad Request",
            str(context.exception),
        )

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_municipal.FocusnfeNfse.process_focus_nfse_document"  # noqa: B950
    )
    def test_eletronic_document_send(self, mock_process_focus_nfse_document):
        """Tests sending of electronic document with simulated responses."""
        # Configuring mock to simulate different responses
        # Mocking response for status 202
        mock_response_202 = MagicMock()
        mock_response_202.status_code = 202
        mock_response_202.json.return_value = {"status": "processando_autorizacao"}

        # Mocking response for status 422
        mock_response_422 = MagicMock()
        mock_response_422.status_code = 422
        mock_response_422.json.return_value = {"codigo": "algum_codigo_erro"}

        # Mocking response for status 500
        mock_response_500 = MagicMock()
        mock_response_500.status_code = 500
        mock_response_500.json.return_value = {"erro": "erro interno"}

        # Simulating sequentially responses for subsequent calls
        mock_process_focus_nfse_document.side_effect = [
            mock_response_202,
            mock_response_422,
            mock_response_500,
        ]

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA  # Setting processor to OCA
        document.document_type_id.code = (
            MODELO_FISCAL_NFSE  # Setting document type to NFSe
        )
        document.document_date = datetime.strptime(
            "2024-01-01T05:10:12", "%Y-%m-%dT%H:%M:%S"
        )  # Setting document date
        document.date_in_out = datetime.strptime(
            "2024-01-01T05:10:12", "%Y-%m-%dT%H:%M:%S"
        )  # Setting date in/out

        document.action_document_confirm()

        # Testing logic for response 202
        document.action_document_send()  # Sending electronic document
        # Here you would verify if the document state was correctly updated
        # This depends on how you implemented the state update logic in your method

        self.assertEqual(
            document.state_edoc,
            SITUACAO_EDOC_ENVIADA,
            "The document state should be updated to sent due to error 422",
        )

        # Testing logic for response 422
        document._eletronic_document_send()  # Sending electronic document again
        self.assertEqual(
            document.state_edoc,
            SITUACAO_EDOC_REJEITADA,
            "The document state should be 'rejected' after processing with status 422",
        )

        # Testing sending of the document with response 500
        document.action_document_send()  # Sending electronic document once more
        self.assertEqual(
            document.state_edoc,
            SITUACAO_EDOC_REJEITADA,
            "The document state should remain 'rejected' "
            "after processing with status 500",
        )

        # Checking if the processing method was called three times,
        # once for each test scenario
        self.assertEqual(
            mock_process_focus_nfse_document.call_count,
            3,
            "The processing method should be called three times",
        )

    def test_cron_document_status_focus(self):
        """Tests scheduled job for updating document status."""
        record = self.nfse_demo
        record.state_edoc = SITUACAO_EDOC_ENVIADA  # Setting document state to 'sent'

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document.search"
        ) as mock_search:
            with patch(
                "odoo.addons.l10n_br_nfse_focus.models.document.Document.filtered"
            ) as mock_filtered:
                with patch(
                    "odoo.addons.l10n_br_nfse_focus.models.document."
                    "Document._document_status"
                ) as mock_document_status:
                    mock_search.return_value = record  # Mocking search return
                    mock_filtered.return_value = record  # Mocking filtered return

                    record._cron_document_status_focus()  # Executing scheduled job

                    self.assertTrue(mock_search)  # Asserting search was executed
                    mock_search.assert_called_once_with(
                        [("state", "in", ["enviada"])], limit=25
                    )  # Asserting search criteria
                    # Asserting document status check
                    mock_document_status.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.document.Document.cancel_document_focus"
    )
    def test_exec_before_SITUACAO_EDOC_CANCELADA(self, mock_cancel_document_focus):
        """Tests execution before setting document status to cancelled."""
        record = self.nfse_demo
        record.processador_edoc = PROCESSADOR_OCA
        mock_cancel_document_focus.return_value = (
            True  # Simulating successful cancellation
        )
        result = record._before_document_cancel()  # Executing before status change
        # Asserting cancellation was attempted
        mock_cancel_document_focus.assert_called_once()
        self.assertEqual(
            result, mock_cancel_document_focus.return_value
        )  # Asserting expected result

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.document.Document.cancel_document_focus"
    )
    def test_exec_before_cancelada_other_provider(self, mock_cancel_document_focus):
        record = self.nfse_demo
        record.company_id.provedor_nfse = False

        result = record._before_document_cancel()

        mock_cancel_document_focus.assert_not_called()
        self.assertTrue(result)

    def test_filter_focusnfe_nacional(self):
        """Tests filtering of NFSe Nacional documents."""
        record = self.nfse_demo
        record.company_id.provedor_nfse = "focusnfe"
        record.company_id.focusnfe_nfse_type = "nfse_nacional"

        result = filter_focusnfe_nacional(record)

        self.assertEqual(record.company_id.provedor_nfse, "focusnfe")
        self.assertEqual(record.company_id.focusnfe_nfse_type, "nfse_nacional")
        self.assertEqual(result, True)

        record.company_id.focusnfe_nfse_type = "nfse"
        result = filter_focusnfe_nacional(record)
        self.assertEqual(result, False)

    def test_filter_focusnfe_municipal(self):
        """Tests filtering of NFSe Municipal documents."""
        record = self.nfse_demo
        record.company_id.provedor_nfse = "focusnfe"
        record.company_id.focusnfe_nfse_type = "nfse"

        result = filter_focusnfe_municipal(record)

        self.assertEqual(record.company_id.provedor_nfse, "focusnfe")
        self.assertEqual(record.company_id.focusnfe_nfse_type, "nfse")
        self.assertEqual(result, True)

        record.company_id.focusnfe_nfse_type = "nfse_nacional"
        result = filter_focusnfe_municipal(record)
        self.assertEqual(result, False)

    @patch("odoo.addons.l10n_br_nfse_focus.models.base.requests.request")
    def test_process_focus_nfse_nacional_document(self, mock_post):
        """Tests NFSe Nacional document processing with mocked POST request."""
        mock_post.return_value.status_code = 202
        mock_post.return_value.json.return_value = {"status": "processando_autorizacao"}

        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": PAYLOAD[0]["rps"],
            "service": PAYLOAD[1]["service"],
            "recipient": PAYLOAD[2]["recipient"],
        }

        result = nfse_nacional.process_focus_nfse_nacional_document(
            edoc, "12345", self.company, self.tpAmb
        )

        self.assertEqual(result.status_code, 202)
        self.assertEqual(result.json(), {"status": "processando_autorizacao"})

    @patch("odoo.addons.l10n_br_nfse_focus.models.base.requests.request")
    def test_query_focus_nfse_nacional_by_ref(self, mock_get):
        """Tests NFSe Nacional query by reference with mocked GET request."""
        mock_get.return_value.status_code = 200
        mock_get.return_value.json.return_value = {
            "status": "autorizado",
            "numero": "12345",
            "codigo_verificacao": "12345678901234567890",
        }

        nfse_nacional = self.env["focusnfe.nfse.nacional"]

        result = nfse_nacional.query_focus_nfse_nacional_by_ref(
            "12345", self.company, self.tpAmb
        )

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["status"], "autorizado")

    @patch("odoo.addons.l10n_br_nfse_focus.models.base.requests.request")
    def test_cancel_focus_nfse_nacional_document(self, mock_delete):
        """Tests NFSe Nacional document cancellation with mocked DELETE request."""
        mock_delete.return_value.status_code = 200
        mock_delete.return_value.json.return_value = {"status": "cancelado"}

        nfse_nacional = self.env["focusnfe.nfse.nacional"]

        result = nfse_nacional.cancel_focus_nfse_nacional_document(
            "12345", "Teste de cancelamento", self.company, self.tpAmb
        )

        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["status"], "cancelado")

    def test_prepare_payload_nacional(self):
        """Tests NFSe Nacional payload preparation."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": PAYLOAD[0]["rps"],
            "service": PAYLOAD[1]["service"],
            "recipient": PAYLOAD[2]["recipient"],
        }

        # Set company city for IBGE code
        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertIn("data_emissao", payload)
        self.assertIn("data_competencia", payload)
        self.assertIn("cnpj_prestador", payload)
        self.assertIn("cnpj_tomador", payload)
        self.assertIn("codigo_tributacao_nacional_iss", payload)
        self.assertNotIn("indicador_destinatario", payload)
        self.assertIn("valor_servico", payload)

    def test_prepare_payload_nacional_sends_desconto_incondicionado(self):
        """Tests the unconditional discount (vDescIncond) reaches the payload.

        valor_desconto_incondicionado (the line's "Discount Value") must be
        forwarded as desconto_incondicionado, the NFS-e Nacional JSON field
        name, or the DANFSe prints "Desconto Incondicionado: -" even when a
        discount was entered on the invoice line.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": PAYLOAD[0]["rps"],
            "service": dict(PAYLOAD[1]["service"], valor_desconto_incondicionado=20.0),
            "recipient": PAYLOAD[2]["recipient"],
        }

        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertEqual(payload.get("desconto_incondicionado"), 20.0)

    def test_prepare_payload_nacional_send_im_prestador(self):
        """Tests that the provider IM is sent when the company option is enabled."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": PAYLOAD[0]["rps"],
            "service": PAYLOAD[1]["service"],
            "recipient": PAYLOAD[2]["recipient"],
        }

        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")
        self.company.focusnfe_nfse_nacional_send_im_prestador = True

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertEqual(payload.get("inscricao_municipal_prestador"), "12345")

    def test_prepare_payload_nacional_suppress_im_prestador(self):
        """Tests that the provider IM is omitted when the company option is disabled.

        Some municipalities (e.g. Porto Alegre/RS) do not have the provider's
        Municipal Registration registered in the national CNC NFS-e environment,
        and the DPS is rejected if the field is informed in that case.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": PAYLOAD[0]["rps"],
            "service": PAYLOAD[1]["service"],
            "recipient": PAYLOAD[2]["recipient"],
        }

        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")
        self.company.focusnfe_nfse_nacional_send_im_prestador = False

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertNotIn("inscricao_municipal_prestador", payload)

    def test_prepare_payload_nacional_sends_aliquota_simples_optante(self):
        """Tests aliquota is sent for a Simples Nacional optante provider.

        percentual_aliquota_relativa_municipio must be informed when the
        provider is optante do Simples Nacional (codigo_opcao_simples_nacional
        == 2), matching the Sistema Nacional NFS-e requirement.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": dict(PAYLOAD[0]["rps"], optante_simples_nacional="1"),
            "service": PAYLOAD[1]["service"],
            "recipient": PAYLOAD[2]["recipient"],
        }

        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertEqual(payload.get("codigo_opcao_simples_nacional"), 2)
        self.assertIn("percentual_aliquota_relativa_municipio", payload)

    def test_prepare_payload_nacional_suppresses_aliquota_non_simples_no_special_regime(
        self,
    ):
        """Tests aliquota is omitted for a non-Simples provider without special regime.

        The Sistema Nacional NFS-e rejects percentual_aliquota_relativa_municipio
        (error E0617) whenever the provider is not optante do Simples Nacional
        (codigo_opcao_simples_nacional == 1), regardless of
        regime_especial_tributacao, for municipalities active in the national
        system.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": dict(
                PAYLOAD[0]["rps"],
                optante_simples_nacional="2",
                regime_especial_tributacao="0",
            ),
            "service": PAYLOAD[1]["service"],
            "recipient": PAYLOAD[2]["recipient"],
        }

        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertEqual(payload.get("codigo_opcao_simples_nacional"), 1)
        self.assertNotIn("percentual_aliquota_relativa_municipio", payload)

    def test_prepare_payload_nacional_suppresses_aliquota_special_regime(self):
        """Tests aliquota is omitted for a non-Simples provider with special regime.

        A provider that is neither optante do Simples Nacional nor free of a
        special municipal taxation regime must not have the aliquota field
        sent, matching the pre-existing behavior for that combination.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": dict(
                PAYLOAD[0]["rps"],
                optante_simples_nacional="2",
                regime_especial_tributacao="1",
            ),
            "service": PAYLOAD[1]["service"],
            "recipient": PAYLOAD[2]["recipient"],
        }

        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertEqual(payload.get("codigo_opcao_simples_nacional"), 1)
        self.assertNotIn("percentual_aliquota_relativa_municipio", payload)

    def test_prepare_payload_nacional_sends_finalidade_emissao(self):
        """Tests finalidade_emissao (finNFSe) is always sent to the payload.

        finNFSe is a mandatory Reforma Tributaria element; the Sistema
        Nacional NFS-e rejects the DPS (error at the infDPS sequence level)
        when it is missing. It must default to "0" (regular NFS-e) when the
        RPS does not carry it, and forward the RPS value otherwise.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": PAYLOAD[0]["rps"],
            "service": PAYLOAD[1]["service"],
            "recipient": PAYLOAD[2]["recipient"],
        }

        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertEqual(payload.get("finalidade_emissao"), "0")

        edoc["rps"] = dict(PAYLOAD[0]["rps"], finalidade_emissao="2")
        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertEqual(payload.get("finalidade_emissao"), "2")

    def test_prepare_service_basic_nacional_consumidor_final_default(self):
        """Tests consumidor_final (indFinal) defaults to "0" when absent.

        indFinal is a mandatory Reforma Tributaria element; it must still
        be sent even when the upstream service dict does not carry
        "consumidor_final" (e.g. older callers/fixtures).
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]

        result = nfse_nacional._prepare_service_basic_nacional(PAYLOAD[1]["service"])

        self.assertEqual(result["consumidor_final"], "0")

    def test_prepare_payload_nacional_sends_consumidor_final(self):
        """Tests consumidor_final is forwarded from the service dict."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": PAYLOAD[0]["rps"],
            "service": dict(PAYLOAD[1]["service"], consumidor_final="1"),
            "recipient": PAYLOAD[2]["recipient"],
        }

        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertEqual(payload.get("consumidor_final"), "1")

    def test_prepare_service_basic_nacional_ibs_cbs_fields(self):
        """Tests IBS/CBS (Reforma Tributaria) fields are read from service_info.

        codigo_indicador_operacao (cIndOp) and the ibs_cbs_* fields must be
        forwarded so the NFS-e Nacional "IBSCBS/valores" XML block can be
        built; without them the Sistema Nacional rejects the DPS for
        missing IBSCBS children.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service_info = dict(
            PAYLOAD[1]["service"],
            codigo_indicador_operacao="030102",
            ibs_cbs_classificacao_tributaria="000001",
            ibs_cbs_situacao_tributaria="000",
            ibs_cbs_base_calculo=91.35,
            ibs_uf_aliquota=0.10,
            cbs_aliquota=0.90,
            ibs_uf_valor=0.09,
            cbs_valor=0.82,
        )

        result = nfse_nacional._prepare_service_basic_nacional(service_info)

        self.assertEqual(result["codigo_indicador_operacao"], "030102")
        self.assertEqual(result["ibs_cbs_classificacao_tributaria"], "000001")
        self.assertEqual(result["ibs_cbs_situacao_tributaria"], "000")
        self.assertEqual(result["ibs_cbs_base_calculo"], 91.35)
        self.assertEqual(result["ibs_uf_aliquota"], 0.10)
        self.assertEqual(result["ibs_mun_aliquota"], 0.0)
        self.assertEqual(result["cbs_aliquota"], 0.90)
        self.assertEqual(result["ibs_uf_valor"], 0.09)
        self.assertEqual(result["ibs_mun_valor"], 0.0)
        self.assertEqual(result["cbs_valor"], 0.82)

    def test_prepare_service_basic_nacional_ibs_cbs_aliquota_none_when_absent(self):
        """Tests ibs_uf/cbs aliquota and valor fall back to None, not 0.0.

        When the fiscal line has no IBS/CBS tax configured (ibs_percent/
        cbs_percent falsy), Focus NFe expects the field omitted/null rather
        than a literal zero.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]

        result = nfse_nacional._prepare_service_basic_nacional(PAYLOAD[1]["service"])

        self.assertIsNone(result["ibs_uf_aliquota"])
        self.assertIsNone(result["cbs_aliquota"])
        self.assertIsNone(result["ibs_uf_valor"])
        self.assertIsNone(result["cbs_valor"])
        self.assertEqual(result["ibs_mun_aliquota"], 0.0)
        self.assertEqual(result["ibs_mun_valor"], 0.0)

    def test_prepare_payload_nacional_sends_ibs_cbs_fields(self):
        """Tests the IBS/CBS fields reach the final Nacional payload."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        edoc = {
            "rps": PAYLOAD[0]["rps"],
            "service": dict(
                PAYLOAD[1]["service"],
                codigo_indicador_operacao="030102",
                ibs_cbs_classificacao_tributaria="000001",
                ibs_cbs_situacao_tributaria="000",
                ibs_cbs_base_calculo=91.35,
                ibs_uf_aliquota=0.10,
                cbs_aliquota=0.90,
                ibs_uf_valor=0.09,
                cbs_valor=0.82,
            ),
            "recipient": PAYLOAD[2]["recipient"],
        }

        self.company.city_id = self.env.ref("l10n_br_base.city_3550308")

        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)

        self.assertEqual(payload.get("codigo_indicador_operacao"), "030102")
        self.assertEqual(payload.get("indicador_destinatario"), "0")
        self.assertEqual(payload.get("ibs_cbs_classificacao_tributaria"), "000001")
        self.assertEqual(payload.get("ibs_cbs_situacao_tributaria"), "000")
        self.assertEqual(payload.get("ibs_cbs_base_calculo"), 91.35)
        self.assertEqual(payload.get("ibs_uf_aliquota"), 0.10)
        self.assertEqual(payload.get("ibs_mun_aliquota"), 0.0)
        self.assertEqual(payload.get("cbs_aliquota"), 0.90)
        self.assertEqual(payload.get("ibs_uf_valor"), 0.09)
        self.assertEqual(payload.get("ibs_mun_valor"), 0.0)
        self.assertEqual(payload.get("cbs_valor"), 0.82)

    def test_prepare_service_basic_nacional_tipo_retencao_iss_override(self):
        """Tests that tipo_retencao_iss is forced to '1' for tributacao_iss 2/3/4.

        Even when iss_retido indicates retention, exigibilidade codes 2, 3 and 4
        (isento/imune/exportacao) must never report ISS as retido.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service_info = dict(
            PAYLOAD[1]["service"], iss_retido="1", codigo_tributacao_iss=2
        )

        result = nfse_nacional._prepare_service_basic_nacional(service_info)

        self.assertEqual(result["tipo_retencao_iss"], 1)

    def test_prepare_tax_data_nacional_situacao_isenta_zeroes_base(self):
        """Tests that base_calculo_pis_cofins is zeroed for isenta/imune situations."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service_info = {
            "situacao_tributaria_pis": "00",
            "base_calculo_pis": 100.0,
        }

        result = nfse_nacional._prepare_tax_data_nacional(service_info, 100.0)

        self.assertEqual(result["base_calculo_pis_cofins"], 0.0)

    def test_prepare_tax_data_nacional_situacao_tributada_uses_valor_servico(self):
        """Tests that a taxable situation with no base falls back to valor_servico."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service_info = {"situacao_tributaria_pis": "01"}

        result = nfse_nacional._prepare_tax_data_nacional(service_info, 150.0)

        self.assertEqual(result["base_calculo_pis_cofins"], 150.0)

    def test_prepare_dados_servico_nacional_exposes_withholding_tax_data(self):
        """Tests that NFSe Nacional receives retention bases and rates."""
        document = self.nfse_demo
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        line = document.fiscal_line_ids.filtered(lambda line: line.product_id)[:1]
        self.assertTrue(line)

        line.write(
            {
                "pis_wh_base": 100.0,
                "pis_wh_percent": 0.65,
                "pis_wh_value": 0.65,
                "cofins_wh_base": 100.0,
                "cofins_wh_percent": 3.0,
                "cofins_wh_value": 3.0,
            }
        )

        service_data = document._prepare_dados_servico()

        self.assertEqual(service_data["base_calculo_pis_retido"], 100.0)
        self.assertEqual(service_data["aliquota_pis_retido"], 0.65)
        self.assertEqual(service_data["base_calculo_cofins_retido"], 100.0)
        self.assertEqual(service_data["aliquota_cofins_retido"], 3.0)

    def test_prepare_tax_data_nacional_uses_nominal_tax_trio(self):
        """Tests the nominal base, rate and value are sent together.

        The rate is the one configured on the tax, not derived from the value,
        so a value that does not match base x rate is not hidden by the payload.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service_info = {
            "situacao_tributaria_pis": "01",
            "base_calculo_pis": 100.0,
            "base_calculo_cofins": 100.0,
            "aliquota_pis": 1.65,
            "aliquota_cofins": 7.6,
            "valor_pis": 1.65,
            "valor_cofins": 7.6,
        }

        result = nfse_nacional._prepare_tax_data_nacional(service_info, 100.0)

        self.assertEqual(result["base_calculo_pis_cofins"], 100.0)
        self.assertEqual(result["aliquota_pis"], "1.65")
        self.assertEqual(result["aliquota_cofins"], "7.60")
        self.assertEqual(result["valor_pis"], 1.65)
        self.assertEqual(result["valor_cofins"], 7.6)

    def test_prepare_tax_data_nacional_uses_withholding_tax_trio(self):
        """Tests the withholding base, rate and value are sent together when the
        tax is retained, instead of mixing the withheld value with the nominal
        rate."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service_info = {
            "situacao_tributaria_pis": "01",
            "base_calculo_pis": 200.0,
            "base_calculo_cofins": 200.0,
            "aliquota_pis": 1.65,
            "aliquota_cofins": 7.6,
            "valor_pis": 3.3,
            "valor_cofins": 15.2,
            "base_calculo_pis_retido": 100.0,
            "base_calculo_cofins_retido": 100.0,
            "aliquota_pis_retido": 0.65,
            "aliquota_cofins_retido": 3.0,
            "valor_pis_retido": 0.65,
            "valor_cofins_retido": 3.0,
        }

        result = nfse_nacional._prepare_tax_data_nacional(service_info, 200.0)

        self.assertEqual(result["base_calculo_pis_cofins"], 100.0)
        self.assertEqual(result["aliquota_pis"], "0.65")
        self.assertEqual(result["aliquota_cofins"], "3.00")
        self.assertEqual(result["valor_pis"], 0.65)
        self.assertEqual(result["valor_cofins"], 3.0)
        self.assertEqual(result["tipo_retencao_pis_cofins"], "4")

    def test_prepare_tax_data_nacional_zeroes_exempt_cst_values(self):
        """Tests exempt CSTs keep base, rates and values consistent at zero."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        for cst in ("00", "08", "09"):
            service_info = {
                "situacao_tributaria_pis": cst,
                "base_calculo_pis": 100.0,
                "base_calculo_cofins": 100.0,
                "aliquota_pis": 1.65,
                "aliquota_cofins": 7.6,
                "valor_pis": 1.65,
                "valor_cofins": 7.6,
            }

            result = nfse_nacional._prepare_tax_data_nacional(service_info, 100.0)

            with self.subTest(cst=cst):
                self.assertEqual(result["base_calculo_pis_cofins"], 0.0)
                self.assertEqual(result["aliquota_pis"], "0.00")
                self.assertEqual(result["aliquota_cofins"], "0.00")
                self.assertEqual(result["valor_pis"], 0.0)
                self.assertEqual(result["valor_cofins"], 0.0)

    def test_compute_tipo_retencao_pis_cofins_nt007_codes(self):
        """Tests the NT 007 tpRetPisCofins code for every retention combination.

        Legacy codes "1" and "2" must never be returned; only "0" and
        "3"-"9" are valid for NFSe Nacional after NT 007.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        compute = nfse_nacional._compute_tipo_retencao_pis_cofins

        self.assertEqual(compute(False, False, False), "0")
        self.assertEqual(compute(True, False, False), "5")
        self.assertEqual(compute(False, True, False), "6")
        self.assertEqual(compute(False, False, True), "8")
        self.assertEqual(compute(True, True, False), "4")
        self.assertEqual(compute(True, False, True), "9")
        self.assertEqual(compute(False, True, True), "7")
        self.assertEqual(compute(True, True, True), "3")

    def test_prepare_tax_data_nacional_no_retention_uses_code_zero(self):
        """Tests that no retention maps to code "0", not the legacy code "2"."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service_info = {
            "valor_pis": 2.48,
            "valor_cofins": 11.4,
            "valor_pis_retido": 0,
            "valor_cofins_retido": 0,
            "valor_csll_retido": 0,
        }

        result = nfse_nacional._prepare_tax_data_nacional(service_info, 150.0)

        self.assertEqual(result["tipo_retencao_pis_cofins"], "0")
        self.assertEqual(result["valor_csll"], 0.0)

    def test_prepare_tax_data_nacional_full_retention_uses_code_three(self):
        """Tests that PIS+COFINS+CSLL retention maps to code "3".

        valor_csll must carry the sum of the three retained amounts,
        as required by NT 007.
        """
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service_info = {
            "valor_pis_retido": 2.60,
            "valor_cofins_retido": 12.0,
            "valor_csll_retido": 4.0,
        }

        result = nfse_nacional._prepare_tax_data_nacional(service_info, 150.0)

        self.assertEqual(result["tipo_retencao_pis_cofins"], "3")
        self.assertEqual(result["valor_csll"], 18.6)

    def test_prepare_tax_data_nacional_pis_only_retention_uses_code_five(self):
        """Tests that PIS-only retention maps to code "5"."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service_info = {"valor_pis_retido": 1.0}

        result = nfse_nacional._prepare_tax_data_nacional(service_info, 150.0)

        self.assertEqual(result["tipo_retencao_pis_cofins"], "5")
        self.assertEqual(result["valor_csll"], 1.0)

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional.FocusnfeNfseNacional.process_focus_nfse_nacional_document"  # noqa: B950
    )
    def test_eletronic_document_send_nacional(self, mock_process):
        """Tests sending electronic document for NFSe Nacional."""
        mock_response = MagicMock()
        mock_response.status_code = 202
        mock_response.json.return_value = {"status": "processando_autorizacao"}
        mock_process.return_value = mock_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.document_date = datetime.strptime(
            "2024-01-01T05:10:12", "%Y-%m-%dT%H:%M:%S"
        )
        document.date_in_out = datetime.strptime(
            "2024-01-01T05:10:12", "%Y-%m-%dT%H:%M:%S"
        )

        document.action_document_confirm()

        document.action_document_send()

        self.assertEqual(document.state_edoc, SITUACAO_EDOC_ENVIADA)
        mock_process.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional.FocusnfeNfseNacional.query_focus_nfse_nacional_by_ref"  # noqa: B950
    )
    def test_document_status_nacional(self, mock_query):
        """Tests document status check for NFSe Nacional."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "autorizado",
            "data_emissao": "2024-01-01T05:10:12-03:00",
            "numero": "12345",
            "codigo_verificacao": "12345678901234567890",
        }
        mock_query.return_value = mock_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.state_edoc = SITUACAO_EDOC_ENVIADA
        document.document_date = datetime.now()
        document.date_in_out = datetime.now()

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.requests.get"
        ) as mock_get:
            mock_get.return_value.content.decode.return_value = "<xml>test</xml>"
            result = document._document_status()

        self.assertIn("autorizado", result)
        mock_query.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional.FocusnfeNfseNacional.cancel_focus_nfse_nacional_document"  # noqa: B950
    )
    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional.FocusnfeNfseNacional.query_focus_nfse_nacional_by_ref"  # noqa: B950
    )
    def test_cancel_document_focus_nacional(self, mock_query, mock_cancel):
        """Tests document cancellation for NFSe Nacional."""
        # Mock query response - not cancelled yet
        mock_query_response = MagicMock()
        mock_query_response.status_code = 200
        mock_query_response.json.return_value = {"status": "autorizado"}
        mock_query.return_value = mock_query_response

        # Mock cancel response
        mock_cancel_response = MagicMock()
        mock_cancel_response.status_code = 200
        mock_cancel_response.json.return_value = {"status": "cancelado"}
        mock_cancel.return_value = mock_cancel_response

        # Mock query response after cancellation
        mock_query_response_after = MagicMock()
        mock_query_response_after.status_code = 200
        mock_query_response_after.json.return_value = {
            "status": "cancelado",
            "url_danfse": "https://example.com/danfse.pdf",
        }
        mock_query.side_effect = [
            mock_query_response,
            mock_query_response_after,
        ]

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.cancel_reason = "Teste de cancelamento"

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.requests.get"
        ) as mock_get:
            mock_get.return_value.content = b"%PDF-test%%EOF"
            result = document.cancel_document_focus()

        self.assertEqual(result.status_code, 200)
        mock_cancel.assert_called_once()

    def test_parse_authorization_datetime(self):
        """Tests parsing authorization datetime from JSON data."""
        document = self.nfse_demo
        json_data = {"data_emissao": "2024-01-01T05:10:12-03:00"}

        result = document._parse_authorization_datetime(json_data)

        self.assertIsInstance(result, datetime)
        self.assertEqual(result.year, 2024)
        self.assertEqual(result.month, 1)
        self.assertEqual(result.day, 1)

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_fetch_xml_from_path_success(self, mock_get):
        """Tests successful XML fetch from path."""
        document = self.nfse_demo
        document.nfse_environment = "1"
        xml_path = "/v2/nfse/12345.xml"
        mock_get.return_value.content.decode.return_value = "<xml>test</xml>"

        result = document._fetch_xml_from_path(document, xml_path)

        self.assertEqual(result, "<xml>test</xml>")
        mock_get.assert_called_once()

    @patch("odoo.addons.l10n_br_nfse_focus.models.document._logger.warning")
    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_fetch_xml_from_path_error(self, mock_get, mock_warning):
        """Tests XML fetch from path with error."""
        document = self.nfse_demo
        document.nfse_environment = "1"
        xml_path = "/v2/nfse/12345.xml"
        mock_get.side_effect = Exception("Connection error")

        result = document._fetch_xml_from_path(document, xml_path)

        self.assertEqual(result, "")
        mock_get.assert_called_once()
        mock_warning.assert_called_once()

    def test_fetch_xml_from_path_empty(self):
        """Tests XML fetch with empty path."""
        document = self.nfse_demo
        result = document._fetch_xml_from_path(document, "")
        self.assertEqual(result, "")

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_fetch_pdf_from_urls_url_first(self, mock_get):
        """Tests PDF fetch using url first."""
        document = self.nfse_demo
        document.company_id.focusnfe_nfse_force_odoo_danfse = False
        document.company_id.nfse_ssl_verify = True
        json_data = {"url": "https://example.com/pdf.pdf"}
        mock_get.return_value.content = b"%PDF-test%%EOF"

        result = document._fetch_pdf_from_urls(document, json_data, use_url_first=True)

        self.assertEqual(result, b"%PDF-test%%EOF")
        mock_get.assert_called_once()

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_fetch_pdf_from_urls_url_danfse(self, mock_get):
        """Tests PDF fetch using url_danfse."""
        document = self.nfse_demo
        document.company_id.focusnfe_nfse_force_odoo_danfse = False
        document.company_id.nfse_ssl_verify = True
        json_data = {"url_danfse": "https://example.com/danfse.pdf"}
        mock_get.return_value.content = b"%PDF-test%%EOF"

        result = document._fetch_pdf_from_urls(document, json_data, use_url_first=False)

        self.assertEqual(result, b"%PDF-test%%EOF")
        mock_get.assert_called_once()

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_fetch_pdf_from_urls_invalid_pdf(self, mock_get):
        """Tests PDF fetch with invalid PDF content."""
        document = self.nfse_demo
        document.company_id.focusnfe_nfse_force_odoo_danfse = False
        document.company_id.nfse_ssl_verify = True
        json_data = {"url": "https://example.com/invalid.pdf"}
        mock_get.return_value.content = b"invalid content"

        result = document._fetch_pdf_from_urls(document, json_data, use_url_first=True)

        self.assertIsNone(result)

    def test_fetch_pdf_from_urls_force_odoo_danfse(self):
        """Tests PDF fetch when force_odoo_danfse is True."""
        document = self.nfse_demo
        document.company_id.focusnfe_nfse_force_odoo_danfse = True
        json_data = {"url": "https://example.com/pdf.pdf"}

        result = document._fetch_pdf_from_urls(document, json_data, use_url_first=True)

        self.assertIsNone(result)

    @patch("odoo.addons.l10n_br_nfse_focus.models.document._logger.warning")
    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_fetch_pdf_from_urls_error(self, mock_get, mock_warning):
        """Tests PDF fetch with error."""
        document = self.nfse_demo
        document.company_id.focusnfe_nfse_force_odoo_danfse = False
        document.company_id.nfse_ssl_verify = True
        json_data = {"url": "https://example.com/pdf.pdf"}
        mock_get.side_effect = Exception("Connection error")

        result = document._fetch_pdf_from_urls(document, json_data, use_url_first=True)

        self.assertIsNone(result)
        mock_warning.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional.FocusnfeNfseNacional.query_focus_nfse_nacional_by_ref"  # noqa: B950
    )
    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_process_authorized_status_nacional(self, mock_get, mock_query):
        """Tests processing authorized status for NFSe Nacional."""
        mock_query_response = MagicMock()
        mock_query_response.status_code = 200
        mock_query_response.json.return_value = {
            "status": "autorizado",
            "data_emissao": "2024-01-01T05:10:12-03:00",
            "numero": "12345",
            "codigo_verificacao": "12345678901234567890",
        }
        mock_query.return_value = mock_query_response
        mock_get.return_value.content.decode.return_value = "<xml>test</xml>"

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.company_id.focusnfe_nfse_force_odoo_danfse = False
        document.state_edoc = SITUACAO_EDOC_ENVIADA
        document.nfse_environment = "1"
        json_data = {
            "status": "autorizado",
            "data_emissao": "2024-01-01T05:10:12-03:00",
            "numero": "12345",
            "codigo_verificacao": "12345678901234567890",
            "url_danfse": "https://example.com/danfse.pdf",
            "caminho_xml_nota_fiscal": "/v2/nfsen/12345.xml",
        }

        # Create authorization event to trigger the state change
        # Create a real event in the database
        auth_event = self.env["l10n_br_fiscal.event"].create(
            {
                "type": "0",
                "company_id": document.company_id.id,
                "document_type_id": document.document_type_id.id,
                "document_serie_id": document.document_serie_id.id,
                "document_number": document.document_number or "TEST001",
            }
        )
        document.authorization_event_id = auth_event

        with patch(
            "odoo.addons.l10n_br_fiscal_edi.models.document.Document._trigger_fsm"
        ) as mock_trigger_fsm:
            with patch(
                "odoo.addons.l10n_br_nfse_focus.models.document.Document.make_focus_nfse_pdf"
            ) as mock_make_pdf:
                with patch(
                    "odoo.addons.l10n_br_fiscal_edi.models.document_event.Event.set_done"
                ) as mock_set_done:
                    with patch(
                        "odoo.addons.l10n_br_nfse_focus.models.document.Document._fetch_xml_from_path"
                    ) as mock_fetch_xml:
                        mock_fetch_xml.return_value = b"<xml>test</xml>"
                        mock_get.return_value.content = b"%PDF-test%%EOF"
                        document._process_authorized_status_nacional(
                            document,
                            json_data,
                        )

                    mock_trigger_fsm.assert_called_once_with("action_authorize")
                    mock_make_pdf.assert_called_once()
                    mock_set_done.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_municipal.FocusnfeNfse.query_focus_nfse_by_rps"  # noqa: B950
    )
    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_process_authorized_status_municipal(self, mock_get, mock_query):
        """Tests processing authorized status for NFSe Municipal."""
        mock_query_response = MagicMock()
        mock_query_response.status_code = 200
        mock_query_response.json.return_value = {
            "status": "autorizado",
            "data_emissao": "2024-01-01T05:10:12-03:00",
            "numero": "12345",
            "codigo_verificacao": "12345678901234567890",
        }
        mock_query.return_value = mock_query_response
        mock_get.return_value.content.decode.return_value = "<xml>test</xml>"

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse"
        document.company_id.focusnfe_nfse_force_odoo_danfse = False
        document.state_edoc = SITUACAO_EDOC_ENVIADA
        document.nfse_environment = "1"
        json_data = {
            "status": "autorizado",
            "data_emissao": "2024-01-01T05:10:12-03:00",
            "numero": "12345",
            "codigo_verificacao": "12345678901234567890",
            "caminho_xml_nota_fiscal": "/v2/nfse/12345.xml",
            "url": "https://example.com/pdf.pdf",
        }

        # Create authorization event to trigger the state change
        # Create a real event in the database
        auth_event = self.env["l10n_br_fiscal.event"].create(
            {
                "type": "0",
                "company_id": document.company_id.id,
                "document_type_id": document.document_type_id.id,
                "document_serie_id": document.document_serie_id.id,
                "document_number": document.document_number or "TEST001",
            }
        )
        document.authorization_event_id = auth_event

        with patch(
            "odoo.addons.l10n_br_fiscal_edi.models.document.Document._trigger_fsm"
        ) as mock_trigger_fsm:
            with patch(
                "odoo.addons.l10n_br_nfse_focus.models.document.Document.make_focus_nfse_pdf"
            ) as mock_make_pdf:
                with patch(
                    "odoo.addons.l10n_br_fiscal_edi.models.document_event.Event.set_done"
                ) as mock_set_done:
                    mock_get.return_value.content = b"%PDF-test%%EOF"
                    document._process_authorized_status_municipal(document, json_data)

                    mock_trigger_fsm.assert_called_once_with("action_authorize")
                    mock_make_pdf.assert_called_once()
                    mock_set_done.assert_called_once()

    def test_process_error_status(self):
        """Tests processing error status."""
        document = self.nfse_demo
        json_data = {"erros": [{"mensagem": "Error message"}]}

        with patch(
            "odoo.addons.l10n_br_fiscal_edi.models.document.Document._trigger_fsm"
        ) as mock_trigger_fsm:
            document._process_error_status(document, json_data)

            self.assertEqual(document.edoc_error_message, "Message: Error message")
            mock_trigger_fsm.assert_called_once_with("action_reject")

    def test_process_error_status_multiple_errors(self):
        """Tests that all errors are captured with codigo, correcao and mensagem."""
        document = self.nfse_demo
        json_data = {
            "erros": [
                {
                    "codigo": "Erro",
                    "mensagem": (
                        "PROTOCOLO [69418A4FEE659A3C09B7] RPS [35] "
                        "SERIE [1] STATUS [Rejeitado]"
                    ),
                },
                {
                    "codigo": "2",
                    "correcao": "Verifique o CTN cadastrado no serviço.",
                    "mensagem": (
                        "Rps [35]. CTN 07.10.01.000 (07.10) Difere do "
                        "Serviço (07.02) da Nota. Verifique com a Prefeitura!"
                    ),
                },
            ]
        }

        with patch(
            "odoo.addons.l10n_br_fiscal_edi.models.document.Document._trigger_fsm"
        ) as mock_trigger_fsm:
            document._process_error_status(document, json_data)

            expected = (
                "Code: Erro\n"
                "Message: PROTOCOLO [69418A4FEE659A3C09B7] RPS [35] "
                "SERIE [1] STATUS [Rejeitado]"
                "\n\n"
                "Code: 2\n"
                "Correction: Verifique o CTN cadastrado no serviço.\n"
                "Message: Rps [35]. CTN 07.10.01.000 (07.10) Difere do "
                "Serviço (07.02) da Nota. Verifique com a Prefeitura!"
            )
            self.assertEqual(document.edoc_error_message, expected)
            mock_trigger_fsm.assert_called_once_with("action_reject")

    def test_process_error_status_no_errors(self):
        """Tests processing error status without errors list."""
        document = self.nfse_demo
        json_data = {}

        with patch(
            "odoo.addons.l10n_br_fiscal_edi.models.document.Document._trigger_fsm"
        ) as mock_trigger_fsm:
            document._process_error_status(document, json_data)

            mock_trigger_fsm.assert_called_once_with("action_reject")

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_create_cancel_event(self, mock_get):
        """Tests creating cancel event."""
        document = self.nfse_demo
        document.nfse_environment = "1"
        status_json = {
            "caminho_xml_cancelamento": "/v2/nfse/12345_cancel.xml",
        }
        mock_get.return_value.content.decode.return_value = "<xml>cancel</xml>"

        with patch(
            "odoo.addons.l10n_br_fiscal_edi.models.document_event.Event.create_event_save_xml"
        ) as mock_create_event:
            mock_event = MagicMock()
            mock_create_event.return_value = mock_event
            mock_event.set_done = MagicMock()

            result = document.create_cancel_event(status_json, document)

            self.assertEqual(result, mock_event)
            mock_event.set_done.assert_called_once()

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_fetch_and_verify_pdf_content(self, mock_get):
        """Tests fetching and verifying PDF content."""
        document = self.nfse_demo
        document.company_id.nfse_ssl_verify = True
        status_json = {
            "url": "https://example.com/pdf.pdf",
            "url_danfse": "https://example.com/danfse.pdf",
        }
        mock_get.return_value.content = b"%PDF-test%%EOF"

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document.make_focus_nfse_pdf"
        ) as mock_make_pdf:
            document.fetch_and_verify_pdf_content(status_json, document)

            mock_make_pdf.assert_called_once()

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_fetch_and_verify_pdf_content_fallback(self, mock_get):
        """Tests fetching PDF with fallback to url_danfse."""
        document = self.nfse_demo
        document.company_id.nfse_ssl_verify = True
        status_json = {
            "url": "https://example.com/invalid.pdf",
            "url_danfse": "https://example.com/danfse.pdf",
        }
        # First call returns invalid PDF, second returns valid
        mock_get.side_effect = [
            MagicMock(content=b"invalid"),
            MagicMock(content=b"%PDF-test%%EOF"),
        ]

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document.make_focus_nfse_pdf"
        ) as mock_make_pdf:
            document.fetch_and_verify_pdf_content(status_json, document)

            mock_make_pdf.assert_called_once()

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_handle_cancelled_status_force_odoo(self, mock_get):
        """Tests handling cancelled status with force_odoo_danfse."""
        document = self.nfse_demo
        document.company_id.focusnfe_nfse_force_odoo_danfse = True
        status_json = {"url": "https://example.com/pdf.pdf"}

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document.create_cancel_event"
        ) as mock_create_event:
            with patch(
                "odoo.addons.l10n_br_fiscal_edi.models.document.Document.make_pdf"
            ) as mock_make_pdf:
                # Create a real event in the database for the mock to return
                mock_event = self.env["l10n_br_fiscal.event"].create(
                    {
                        "type": "2",
                        "company_id": document.company_id.id,
                        "document_type_id": document.document_type_id.id,
                        "document_serie_id": document.document_serie_id.id,
                        "document_number": document.document_number or "TEST001",
                    }
                )
                mock_create_event.return_value = mock_event

                document._handle_cancelled_status(
                    document, status_json, use_url_first=False
                )

                mock_make_pdf.assert_called_once()

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_handle_cancelled_status_use_url_first(self, mock_get):
        """Tests handling cancelled status with use_url_first."""
        document = self.nfse_demo
        document.company_id.focusnfe_nfse_force_odoo_danfse = False
        document.company_id.nfse_ssl_verify = True
        status_json = {
            "url": "https://example.com/pdf.pdf",
            "url_danfse": "https://example.com/danfse.pdf",
        }
        mock_get.return_value.content = b"%PDF-test%%EOF"

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document.create_cancel_event"
        ) as mock_create_event:
            with patch(
                "odoo.addons.l10n_br_nfse_focus.models.document.Document.fetch_and_verify_pdf_content"  # noqa: B950
            ) as mock_fetch_pdf:
                # Create a real event in the database for the mock to return
                mock_event = self.env["l10n_br_fiscal.event"].create(
                    {
                        "type": "2",
                        "company_id": document.company_id.id,
                        "document_type_id": document.document_type_id.id,
                        "document_serie_id": document.document_serie_id.id,
                        "document_number": document.document_number or "TEST001",
                    }
                )
                mock_create_event.return_value = mock_event

                document._handle_cancelled_status(
                    document, status_json, use_url_first=True
                )

                mock_fetch_pdf.assert_called_once()

    @patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get")
    def test_handle_cancelled_status_url_danfse(self, mock_get):
        """Tests handling cancelled status with url_danfse."""
        document = self.nfse_demo
        document.company_id.focusnfe_nfse_force_odoo_danfse = False
        document.company_id.nfse_ssl_verify = True
        status_json = {"url_danfse": "https://example.com/danfse.pdf"}
        mock_get.return_value.content = b"%PDF-test%%EOF"

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document.create_cancel_event"
        ) as mock_create_event:
            with patch(
                "odoo.addons.l10n_br_nfse_focus.models.document.Document.make_focus_nfse_pdf"
            ) as mock_make_pdf:
                # Create a real event in the database for the mock to return
                mock_event = self.env["l10n_br_fiscal.event"].create(
                    {
                        "type": "2",
                        "company_id": document.company_id.id,
                        "document_type_id": document.document_type_id.id,
                        "document_serie_id": document.document_serie_id.id,
                        "document_number": document.document_number or "TEST001",
                    }
                )
                mock_create_event.return_value = mock_event

                document._handle_cancelled_status(
                    document, status_json, use_url_first=False
                )

                mock_make_pdf.assert_called_once()

    def test_serialize_nacional(self):
        """Tests serialization for NFSe Nacional."""
        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"

        with patch(
            "odoo.addons.l10n_br_nfse.models.document.Document._prepare_lote_rps",
            return_value={"rps": "data"},
        ) as mock_rps:
            with patch(
                "odoo.addons.l10n_br_nfse.models.document.Document._prepare_dados_servico",
                return_value={"service": "data"},
            ) as mock_service:
                with patch(
                    "odoo.addons.l10n_br_nfse.models.document.Document._prepare_dados_tomador",
                    return_value={"recipient": "data"},
                ) as mock_recipient:
                    edocs = []
                    result = document._serialize(edocs)

                    self.assertIsInstance(result, list)
                    mock_rps.assert_called_once()
                    mock_service.assert_called_once()
                    mock_recipient.assert_called_once()

    def test_concat_lines_discriminacao_helper(self):
        """Tests the pure helper that concatenates fiscal line descriptions."""
        SimpleLine = namedtuple("SimpleLine", ["name", "product_id"])
        lines = [
            SimpleLine(name="Linha 1", product_id=True),
            SimpleLine(name="Linha 2", product_id=True),
            SimpleLine(name="Sem produto", product_id=False),
            SimpleLine(name="", product_id=True),
        ]

        result = concat_lines_discriminacao(lines)

        self.assertEqual(result, "Linha 1\nLinha 2")

    def test_concat_lines_discriminacao_helper_truncates(self):
        """Tests that the helper truncates the result to max_length."""
        SimpleLine = namedtuple("SimpleLine", ["name", "product_id"])
        lines = [SimpleLine(name="A" * 3000, product_id=True)]

        result = concat_lines_discriminacao(lines, max_length=2000)

        self.assertEqual(len(result), 2000)

    def test_serialize_nacional_concat_lines_discriminacao_enabled(self):
        """Tests discriminacao concatenation when the company flag is enabled."""
        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.company_id.focusnfe_nfse_nacional_concat_lines_discriminacao = True
        document.document_date = datetime.now()
        document.date_in_out = datetime.now()

        first_line = document.fiscal_line_ids[0]
        first_line.name = "Linha 1 descricao"
        first_line.copy(
            {"name": "Linha 2 descricao", "product_id": first_line.product_id.id}
        )

        edocs = document._serialize([])

        self.assertEqual(
            edocs[-1]["service"]["discriminacao"],
            "Linha 1 descricao\nLinha 2 descricao",
        )

    def test_serialize_nacional_concat_lines_discriminacao_disabled(self):
        """Tests discriminacao keeps only the first line when the flag is disabled."""
        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.company_id.focusnfe_nfse_nacional_concat_lines_discriminacao = False
        document.document_date = datetime.now()
        document.date_in_out = datetime.now()

        first_line = document.fiscal_line_ids[0]
        first_line.name = "Linha 1 descricao"
        first_line.copy(
            {"name": "Linha 2 descricao", "product_id": first_line.product_id.id}
        )

        edocs = document._serialize([])

        self.assertEqual(
            edocs[-1]["service"]["discriminacao"],
            "Linha 1 descricao",
        )

    def test_serialize_municipal(self):
        """Tests serialization for NFSe Municipal."""
        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse"

        with patch(
            "odoo.addons.l10n_br_nfse.models.document.Document._prepare_lote_rps",
            return_value={"rps": "data"},
        ) as mock_rps:
            with patch(
                "odoo.addons.l10n_br_nfse.models.document.Document._prepare_dados_servico",
                return_value={"service": "data"},
            ) as mock_service:
                with patch(
                    "odoo.addons.l10n_br_nfse.models.document.Document._prepare_dados_tomador",
                    return_value={"recipient": "data"},
                ) as mock_recipient:
                    edocs = []
                    result = document._serialize(edocs)

                    self.assertIsInstance(result, list)
                    mock_rps.assert_called_once()
                    mock_service.assert_called_once()
                    mock_recipient.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional.FocusnfeNfseNacional.query_focus_nfse_nacional_by_ref"  # noqa: B950
    )
    def test_process_status_nacional_autorizado(self, mock_query):
        """Tests process status nacional with autorizado status."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "autorizado",
            "data_emissao": "2024-01-01T05:10:12-03:00",
            "numero": "12345",
            "codigo_verificacao": "12345678901234567890",
        }
        mock_query.return_value = mock_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.state_edoc = SITUACAO_EDOC_ENVIADA

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document._process_authorized_status_nacional"  # noqa: B950
        ) as mock_process:
            with patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get"):
                with patch(
                    "odoo.addons.l10n_br_fiscal_edi.models.document.Document._change_state"
                ):
                    result = document._process_status_nacional(document)

                    self.assertIn("autorizado", result)
                    mock_process.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional.FocusnfeNfseNacional.query_focus_nfse_nacional_by_ref"  # noqa: B950
    )
    def test_process_status_nacional_erro(self, mock_query):
        """Tests process status nacional with erro status."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "erro_autorizacao",
            "erros": [{"mensagem": "Error message"}],
        }
        mock_query.return_value = mock_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.state_edoc = SITUACAO_EDOC_ENVIADA

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document"
            ".Document._process_error_status"
        ) as mock_process:
            result = document._process_status_nacional(document)

            self.assertIn("erro_autorizacao", result)
            mock_process.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional"
        ".FocusnfeNfseNacional.query_focus_nfse_nacional_by_ref"
    )
    def test_process_status_nacional_cancelado(self, mock_query):
        """Tests process status nacional with cancelado status."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {"status": "cancelado"}
        mock_query.return_value = mock_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.state_edoc = SITUACAO_EDOC_ENVIADA
        document.cancel_reason = "Teste"

        # Only the provider call is mocked: the document must actually be
        # cancelled locally (regression: calling action_document_cancel()
        # here just returned the wizard action and left the state untouched).
        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document"
            ".cancel_document_focus",
            return_value=True,
        ) as mock_cancel:
            result = document._process_status_nacional(document)

            self.assertIn("cancelado", result)
            mock_cancel.assert_called_once()
        self.assertEqual(document.state_edoc, SITUACAO_EDOC_CANCELADA)

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_municipal"
        ".FocusnfeNfse.query_focus_nfse_by_rps"
    )
    def test_process_status_municipal_autorizado(self, mock_query):
        """Tests process status municipal with autorizado status."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "autorizado",
            "data_emissao": "2024-01-01T05:10:12-03:00",
            "numero": "12345",
            "codigo_verificacao": "12345678901234567890",
        }
        mock_query.return_value = mock_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse"
        document.state_edoc = SITUACAO_EDOC_ENVIADA

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document"
            ".Document._process_authorized_status_municipal"
        ) as mock_process:
            with patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get"):
                with patch(
                    "odoo.addons.l10n_br_fiscal_edi.models.document.Document._change_state"
                ):
                    result = document._process_status_municipal(document)

                    self.assertIn("autorizado", result)
                    mock_process.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_municipal"
        ".FocusnfeNfse.query_focus_nfse_by_rps"
    )
    def test_process_status_municipal_erro(self, mock_query):
        """Tests process status municipal with erro status."""
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.json.return_value = {
            "status": "erro_autorizacao",
            "erros": [{"mensagem": "Error message"}],
        }
        mock_query.return_value = mock_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse"
        document.state_edoc = SITUACAO_EDOC_ENVIADA

        with patch(
            "odoo.addons.l10n_br_fiscal_edi.models.document.Document._trigger_fsm"
        ) as mock_trigger_fsm:
            result = document._process_status_municipal(document)

            self.assertIn("erro_autorizacao", result)
            mock_trigger_fsm.assert_called_once_with("action_reject")

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional"
        ".FocusnfeNfseNacional.process_focus_nfse_nacional_document"
    )
    def test_process_send_nacional_422_autorizada(self, mock_process):
        """Tests process send nacional with 422 and autorizada code."""
        mock_response = MagicMock()
        mock_response.status_code = 422
        mock_response.json.return_value = {"codigo": "nfe_autorizada"}
        mock_process.return_value = mock_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.state_edoc = SITUACAO_EDOC_ENVIADA
        document.document_date = datetime.now()
        document.date_in_out = datetime.now()

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document._document_status"
        ) as mock_status:
            with patch(
                "odoo.addons.l10n_br_fiscal_edi.models.document.Document._trigger_fsm"
            ):
                document._process_send_nacional(document)

                mock_status.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_municipal"
        ".FocusnfeNfse.process_focus_nfse_document"
    )
    def test_process_send_municipal_422_autorizada(self, mock_process):
        """Tests process send municipal with 422 and autorizada code."""
        mock_response = MagicMock()
        mock_response.status_code = 422
        mock_response.json.return_value = {"codigo": "nfe_autorizada"}
        mock_process.return_value = mock_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse"
        document.state_edoc = SITUACAO_EDOC_ENVIADA
        document.document_date = datetime.now()
        document.date_in_out = datetime.now()

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document._document_status"
        ) as mock_status:
            with patch(
                "odoo.addons.l10n_br_fiscal_edi.models.document.Document._trigger_fsm"
            ):
                document._process_send_municipal(document)

                mock_status.assert_called_once()

    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional"
        ".FocusnfeNfseNacional.query_focus_nfse_nacional_by_ref"
    )
    @patch(
        "odoo.addons.l10n_br_nfse_focus.models.nfse_nacional"
        ".FocusnfeNfseNacional.cancel_focus_nfse_nacional_document"
    )
    def test_process_cancel_base_already_cancelled(self, mock_cancel, mock_query):
        """Tests process cancel base when already cancelled."""
        # First query returns cancelled
        mock_query_response = MagicMock()
        mock_query_response.status_code = 200
        mock_query_response.json.return_value = {
            "status": "cancelado",
            "url_danfse": "https://example.com/danfse.pdf",
        }
        mock_query.return_value = mock_query_response

        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.cancel_reason = "Teste"

        def query_method(ref, company, environment):
            return mock_query_response

        def cancel_method(ref, cancel_reason, company, environment):
            mock_cancel_response = MagicMock()
            mock_cancel_response.status_code = 200
            mock_cancel_response.json.return_value = {"status": "cancelado"}
            return mock_cancel_response

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.document.Document._handle_cancelled_status"
        ) as mock_handle:
            with patch("odoo.addons.l10n_br_nfse_focus.models.document.requests.get"):
                result = document._process_cancel_base(
                    document,
                    "12345",
                    query_method,
                    cancel_method,
                    use_url_first=False,
                )

                mock_handle.assert_called_once()
                self.assertEqual(result.status_code, 200)

    def test_focus_json_payload_nacional(self):
        """Tests building the Nacional JSON payload without sending it."""
        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.company_id.city_id = self.env.ref("l10n_br_base.city_3550308")
        document.document_date = datetime.now()
        document.date_in_out = datetime.now()

        payload = document._focus_json_payload()

        self.assertIsInstance(payload, dict)
        self.assertIn("data_emissao", payload)
        self.assertIn("valor_servico", payload)

    def test_focus_json_payload_municipal(self):
        """Tests building the Municipal JSON payload without sending it."""
        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse"
        document.company_id.city_id = self.env.ref("l10n_br_base.city_3550308")
        document.document_date = datetime.now()
        document.date_in_out = datetime.now()

        payload = document._focus_json_payload()

        self.assertIsInstance(payload, dict)
        self.assertIn("prestador", payload)
        self.assertIn("servico", payload)
        self.assertIn("tomador", payload)

    def test_focus_json_payload_not_focus_provider(self):
        """Tests that no payload is built when the company is not on FocusNFE."""
        document = self.nfse_demo
        document.company_id.provedor_nfse = False

        payload = document._focus_json_payload()

        self.assertIsNone(payload)

    def test_view_json_nacional_opens_attachment(self):
        """Tests the "Ver JSON" button generates a downloadable attachment,
        without performing any HTTP request to FocusNFE."""
        document = self.nfse_demo
        document.processador_edoc = PROCESSADOR_OCA
        document.document_type_id.code = MODELO_FISCAL_NFSE
        document.company_id.provedor_nfse = "focusnfe"
        document.company_id.focusnfe_nfse_type = "nfse_nacional"
        document.company_id.city_id = self.env.ref("l10n_br_base.city_3550308")
        document.document_date = datetime.now()
        document.date_in_out = datetime.now()

        with patch(
            "odoo.addons.l10n_br_nfse_focus.models.base.requests.request"
        ) as mock_request:
            action = document.view_json()

            mock_request.assert_not_called()

        self.assertEqual(action["type"], "ir.actions.act_url")
        self.assertEqual(action["target"], "new")

        attachment = self.env["ir.attachment"].browse(int(action["url"].split("/")[3]))
        self.assertEqual(attachment.mimetype, "application/json")
        self.assertEqual(attachment.res_model, document._name)
        self.assertEqual(attachment.res_id, document.id)

        content = json.loads(base64.b64decode(attachment.datas).decode("utf-8"))
        self.assertIn("valor_servico", content)

    def test_view_json_without_focus_payload_raises(self):
        """Tests that view_json() raises when the company is not on FocusNFE."""
        document = self.nfse_demo
        document.company_id.provedor_nfse = False

        with self.assertRaises(UserError):
            document.view_json()

    def test_foreign_trade_group_nacional(self):
        """Foreign trade group is sent only when the service has foreign data."""
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service = dict(PAYLOAD[1]["service"])
        self.assertEqual(nfse_nacional._prepare_foreign_trade_nacional(service), {})

        service["comercio_exterior"] = {
            "moeda_original": "USD",
            "codigo_moeda": "220",
            "valor_servico_moeda_original": 1000.0,
            "taxa_cambio": 4.9,
            "modo_prestacao": "4",
            "vinculo_negocio": "1",
            "mecanismo_prestador": "02",
            "mecanismo_tomador": "03",
        }
        group = nfse_nacional._prepare_foreign_trade_nacional(service)
        self.assertEqual(group["codigo_moeda"], "220")
        self.assertEqual(group["valor_servico_ext"], 1000.0)
        self.assertEqual(group["modo_prestacao"], 4)
        self.assertEqual(group["vinculo_negocio"], 1)
        self.assertEqual(group["mecanismo_comercio_ext_prestador"], "02")
        self.assertEqual(group["mecanismo_comercio_ext_tomador"], "03")

        # Currency without a known BACEN code: the group is not sent.
        service["comercio_exterior"]["codigo_moeda"] = None
        self.assertEqual(nfse_nacional._prepare_foreign_trade_nacional(service), {})

    def test_payload_nacional_carries_foreign_trade(self):
        nfse_nacional = self.env["focusnfe.nfse.nacional"]
        service = dict(PAYLOAD[1]["service"])
        service["valor_servicos"] = 4900.0
        service["comercio_exterior"] = {
            "codigo_moeda": "220",
            "valor_servico_moeda_original": 1000.0,
        }
        edoc = {
            "rps": PAYLOAD[0]["rps"],
            "service": service,
            "recipient": PAYLOAD[2]["recipient"],
        }
        payload = nfse_nacional._prepare_payload_nacional(edoc, self.company)
        self.assertEqual(payload["valor_servico"], 4900.0)
        self.assertEqual(payload["valor_servico_ext"], 1000.0)
        self.assertEqual(payload["codigo_moeda"], "220")
