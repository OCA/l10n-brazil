# Copyright 2026 Victor Gabriel Campos Bittencourt
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import copy
import json
import os
from unittest import mock

from odoo.exceptions import ValidationError
from odoo.tests import tagged

from odoo.addons.l10n_br_cnpj_search.tests.common import TestCnpjCommon

WIZARD_GET = "odoo.addons.l10n_br_cnpj_search.wizard.partner_cnpj_search_wizard.get"
FIXTURE = os.path.join(
    os.path.dirname(__file__), "fixtures", "test_cnpjws_empresa.json"
)


def _response(status_code, body=None, headers=None, reason=""):
    response = mock.Mock()
    response.status_code = status_code
    response.reason = reason
    response.headers = headers or {}
    response.json.return_value = body if body is not None else {}
    return response


@tagged("post_install", "-at_install")
class TestCnpjWs(TestCnpjCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        with open(FIXTURE) as fixture:
            cls.company_data = json.load(fixture)
        cls.webservice = cls.env["l10n_br_cnpj_search.webservice.abstract"]

    def setUp(self):
        super().setUp()
        self.set_param("cnpj_provider", "cnpjws")
        self.set_param("cnpjws_token", "")

    def _search(self, partner, response):
        """Open the CNPJ search wizard for the partner with a mocked response."""
        action = partner.action_open_cnpj_search_wizard()
        with mock.patch(WIZARD_GET, return_value=response) as get:
            wizard = (
                self.env["partner.search.wizard"]
                .with_context(action["context"])
                .create({})
            )
        return wizard, get

    def test_public_api_url_and_headers(self):
        self.assertEqual(self.webservice.get_provider(), "cnpjws")
        self.assertEqual(
            self.webservice.get_api_url("11.444.777/0001-61"),
            "https://publica.cnpj.ws/cnpj/11444777000161",
        )
        self.assertNotIn("x_api_token", self.webservice.get_headers())

    def test_commercial_api_with_token(self):
        self.set_param("cnpjws_token", "abc123")
        self.assertEqual(
            self.webservice.get_api_url("11444777000161"),
            "https://comercial.cnpj.ws/cnpj/11444777000161",
        )
        self.assertEqual(self.webservice.get_headers()["x_api_token"], "abc123")

    def test_cnpjws_success(self):
        partner = self.model.create(
            {"name": "New customer", "cnpj_cpf": "11.444.777/0001-61"}
        )
        wizard, get = self._search(partner, _response(200, self.company_data))
        self.assertEqual(
            get.call_args[0][0], "https://publica.cnpj.ws/cnpj/11444777000161"
        )
        self.assertEqual(wizard.provider_name, "cnpjws")

        wizard.action_update_partner()
        self.assertEqual(partner.company_type, "company")
        self.assertEqual(partner.legal_name, "Empresa Exemplo Ltda")
        self.assertEqual(partner.name, "Empresa Exemplo Ltda")
        self.assertEqual(partner.email, "contato@example.com")
        self.assertEqual(partner.street_name, "Rua Dos Andradas")
        self.assertEqual(partner.street_number, "1000")
        self.assertEqual(partner.street2, "Sala 101")
        self.assertEqual(partner.district, "Centro Historico")
        self.assertEqual(partner.zip, "90020-008")
        self.assertEqual(partner.phone, "(51) 3333-4444")
        self.assertEqual(partner.mobile, "(51) 99999-8888")
        self.assertEqual(partner.state_id.code, "RS")
        self.assertEqual(partner.city_id.ibge_code, "4314902")
        self.assertEqual(partner.country_id.code, "BR")
        # The BA registration is skipped: only the one of the establishment's
        # state is imported.
        self.assertEqual(partner.inscr_est, "0961234563")
        self.assertEqual(partner.equity_capital, 150000)
        self.assertEqual(partner.legal_nature_id.code_unmasked, "2062")
        self.assertEqual(partner.cnae_main_id.code_unmasked, "4689399")
        self.assertEqual(len(partner.cnae_secondary_ids), 2)

    def test_cnpjws_rate_limit(self):
        partner = self.model.create(
            {"name": "Rate limit", "cnpj_cpf": "11.444.777/0001-61"}
        )
        response = _response(429, headers={"x-ratelimit-reset": "42"})
        with self.assertRaisesRegex(ValidationError, "42 seconds"):
            self._search(partner, response)

    def test_cnpjws_rate_limit_without_hint(self):
        partner = self.model.create(
            {"name": "Rate limit", "cnpj_cpf": "11.444.777/0001-61"}
        )
        with self.assertRaisesRegex(ValidationError, "60 seconds"):
            self._search(partner, _response(429))

    def test_cnpjws_not_found(self):
        partner = self.model.create(
            {"name": "Not found", "cnpj_cpf": "11.444.777/0001-61"}
        )
        with self.assertRaises(ValidationError):
            self._search(partner, _response(404, {"status": 404}))

    def test_cnpjws_bad_request_detail(self):
        partner = self.model.create(
            {"name": "Invalid", "cnpj_cpf": "11.444.777/0001-61"}
        )
        response = _response(400, {"status": 400, "detalhes": "CNPJ inválido"})
        with self.assertRaisesRegex(ValidationError, "CNPJ inválido"):
            self._search(partner, response)

    def test_cnpjws_city_by_name_and_phone_without_ddd(self):
        data = copy.deepcopy(self.company_data)
        establishment = data["estabelecimento"]
        establishment["cidade"]["ibge_id"] = 9999999
        establishment["cidade"]["nome"] = "PORTO ALEGRE"
        establishment["ddd2"] = None
        values = self.webservice._cnpjws_import_data(data)
        city = self.env["res.city"].browse(values["city_id"])
        self.assertEqual(city.ibge_code, "4314902")
        self.assertEqual(values["mobile"], "99999-8888")

    def test_cnpjws_ie_and_equity_capital_edge_cases(self):
        data = copy.deepcopy(self.company_data)
        data["estabelecimento"]["inscricoes_estaduais"][1]["ativo"] = False
        data["capital_social"] = "not a number"
        values = self.webservice._cnpjws_import_data(data)
        self.assertFalse(values["inscr_est"])
        self.assertFalse(values["equity_capital"])

        del data["capital_social"]
        values = self.webservice._cnpjws_import_data(data)
        self.assertFalse(values["equity_capital"])
