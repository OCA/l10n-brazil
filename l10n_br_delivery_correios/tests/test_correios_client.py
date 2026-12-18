# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import json
from unittest import mock

import requests

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase

from odoo.addons.l10n_br_delivery_correios.models.correios_api import (
    CORREIOS_HOMOLOG_URL,
    CORREIOS_PROD_URL,
    CorreiosClient,
)

MODULE = "odoo.addons.l10n_br_delivery_correios.models.correios_api"


def _response(status=200, json_data=None, content=b"{}", text="", bad_json=False):
    resp = mock.Mock()
    resp.status_code = status
    resp.content = content
    resp.text = text
    if bad_json:
        resp.json.side_effect = json.JSONDecodeError("no json", "", 0)
    else:
        resp.json.return_value = {} if json_data is None else json_data
    return resp


class TestCorreiosClient(TransactionCase):
    def setUp(self):
        super().setUp()
        self.client = CorreiosClient("user", "code", "0000000000", "homologacao")

    # ------------------------------------------------------------------
    # Construction / headers
    # ------------------------------------------------------------------
    def test_base_url_homologacao(self):
        self.assertEqual(self.client.base_url, CORREIOS_HOMOLOG_URL)

    def test_base_url_producao(self):
        client = CorreiosClient("u", "c", "0", "producao")
        self.assertEqual(client.base_url, CORREIOS_PROD_URL)

    def test_headers_bearer_token(self):
        self.client.token = "abc123"
        headers = self.client._headers()
        self.assertEqual(headers["Authorization"], "Bearer abc123")
        self.assertEqual(headers["Content-Type"], "application/json")

    # ------------------------------------------------------------------
    # authenticate()
    # ------------------------------------------------------------------
    def test_authenticate_success(self):
        with mock.patch(MODULE + ".requests.post") as post:
            post.return_value = _response(201, {"token": "TOK", "expiraEm": "x"})
            data = self.client.authenticate()
        self.assertEqual(data["token"], "TOK")
        self.assertEqual(self.client.token, "TOK")

    def test_authenticate_http_error(self):
        with mock.patch(MODULE + ".requests.post") as post:
            post.return_value = _response(401, text="unauthorized")
            with self.assertRaises(UserError):
                self.client.authenticate()

    def test_authenticate_network_error(self):
        with mock.patch(MODULE + ".requests.post") as post:
            post.side_effect = requests.exceptions.ConnectionError("boom")
            with self.assertRaises(UserError):
                self.client.authenticate()

    # ------------------------------------------------------------------
    # _request() response handling
    # ------------------------------------------------------------------
    def test_request_200_json(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, {"ok": True}, content=b'{"ok": true}')
            self.assertEqual(self.client._request("GET", "/x"), {"ok": True})

    def test_request_201_json(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(201, {"id": "1"}, content=b'{"id":"1"}')
            self.assertEqual(self.client._request("POST", "/x"), {"id": "1"})

    def test_request_204_empty(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(204, content=b"")
            self.assertEqual(self.client._request("DELETE", "/x"), {})

    def test_request_200_empty_content(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, content=b"")
            self.assertEqual(self.client._request("GET", "/x"), {})

    def test_request_200_non_json(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, content=b"PDFDATA", bad_json=True)
            result = self.client._request("GET", "/x")
        self.assertEqual(result, {"raw": b"PDFDATA"})

    def test_request_error_with_msgs(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(
                400, {"msgs": ["error A", "error B"]}, content=b"{}"
            )
            with self.assertRaises(UserError) as cm:
                self.client._request("GET", "/x")
        self.assertIn("error A; error B", str(cm.exception))

    def test_request_error_text_fallback(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(500, text="boom detail", bad_json=True)
            with self.assertRaises(UserError) as cm:
                self.client._request("GET", "/x")
        self.assertIn("boom detail", str(cm.exception))

    def test_request_network_error(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.side_effect = requests.exceptions.Timeout("slow")
            with self.assertRaises(UserError):
                self.client._request("GET", "/x")

    # ------------------------------------------------------------------
    # get_price() parameter building
    # ------------------------------------------------------------------
    def test_get_price_declared_value_code_from_caller(self):
        # The declared-value additional-service code is passed in by the
        # caller; the client never derives it from the product code.
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, {"pcFinal": "10,00"}, content=b"{}")
            self.client.get_price(
                "03220",
                "01310100",
                "20040002",
                500,
                20,
                15,
                10,
                valor_declarado=99.9,
                servico_adicional_vd="019",
            )
            params = req.call_args.kwargs["params"]
        self.assertEqual(params["servicosAdicionais"], "019")
        self.assertEqual(params["vlDeclarado"], "99,90")
        self.assertEqual(params["cepOrigem"], "01310100")

    def test_get_price_declared_value_pac_code(self):
        # PAC (03298) must take 064 - the caller supplies it, so the PAC/SEDEX
        # prefix collision cannot send the wrong code.
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, {"pcFinal": "10,00"}, content=b"{}")
            self.client.get_price(
                "03298",
                "01310100",
                "20040002",
                500,
                20,
                15,
                10,
                valor_declarado=50,
                servico_adicional_vd="064",
            )
            params = req.call_args.kwargs["params"]
        self.assertEqual(params["servicosAdicionais"], "064")

    def test_get_price_declared_value_without_code_is_ignored(self):
        # A declared value without an additional-service code is not sent
        # (avoids guessing the wrong code).
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, {"pcFinal": "10,00"}, content=b"{}")
            self.client.get_price(
                "03220", "01310100", "20040002", 500, 20, 15, 10, valor_declarado=50
            )
            params = req.call_args.kwargs["params"]
        self.assertNotIn("servicosAdicionais", params)
        self.assertNotIn("vlDeclarado", params)

    def test_get_price_without_declared_value(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, {"pcFinal": "10,00"}, content=b"{}")
            self.client.get_price("03220", "01310100", "20040002", 500, 20, 15, 10)
            params = req.call_args.kwargs["params"]
        self.assertNotIn("servicosAdicionais", params)
        self.assertNotIn("vlDeclarado", params)

    def test_get_price_contract_params(self):
        # nuContrato is only sent together with nuDR.
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, {"pcFinal": "10,00"}, content=b"{}")
            self.client.get_price(
                "03220",
                "01310100",
                "20040002",
                500,
                20,
                15,
                10,
                nu_contrato="9912345678",
                nu_dr="72",
            )
            params = req.call_args.kwargs["params"]
        self.assertEqual(params["nuContrato"], "9912345678")
        self.assertEqual(params["nuDR"], "72")

    def test_get_price_contract_without_dr_is_ignored(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, {"pcFinal": "10,00"}, content=b"{}")
            self.client.get_price(
                "03220", "01310100", "20040002", 500, 20, 15, 10, nu_contrato="99"
            )
            params = req.call_args.kwargs["params"]
        self.assertNotIn("nuContrato", params)

    def test_get_price_envelope_omits_dimensions(self):
        # tpObjeto=1 (envelope): dimensions are not sent.
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, {"pcFinal": "10,00"}, content=b"{}")
            self.client.get_price(
                "03220", "01310100", "20040002", 500, 20, 15, 10, formato="1"
            )
            params = req.call_args.kwargs["params"]
        self.assertNotIn("comprimento", params)
        self.assertEqual(params["tpObjeto"], "1")

    # ------------------------------------------------------------------
    # Endpoints (method + path)
    # ------------------------------------------------------------------
    def test_create_prepostagem_endpoint(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(201, {"id": "PP1"}, content=b"{}")
            self.client.create_prepostagem({"a": 1})
            args = req.call_args
        self.assertEqual(args.args[0], "POST")
        self.assertTrue(args.args[1].endswith("/prepostagem/v1/prepostagens"))

    def test_cancel_prepostagem_endpoint(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(204, content=b"")
            self.client.cancel_prepostagem("PP1")
            args = req.call_args
        self.assertEqual(args.args[0], "DELETE")
        self.assertTrue(args.args[1].endswith("/prepostagem/v1/prepostagens/PP1"))

    def test_request_label_payload(self):
        with mock.patch(MODULE + ".requests.request") as req:
            req.return_value = _response(200, {"idRecibo": "R1"}, content=b"{}")
            self.client.request_label(["OBJ1"], "IDC", "0000000000")
            payload = req.call_args.kwargs["json"]
        self.assertEqual(payload["codigosObjeto"], ["OBJ1"])
        self.assertEqual(payload["idCorreios"], "IDC")
        self.assertEqual(payload["imprimeRemetente"], "S")
