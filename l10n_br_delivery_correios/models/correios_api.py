# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""HTTP client for the Correios CWS REST API (Correios Web Services).

Official documentation:
https://www.correios.com.br/atendimento/developers

Flow:
  1. POST /token/v1/autentica/cartaopostagem  (Basic auth: user + access code)
  2. Further calls use the header "Authorization: Bearer <token>"
"""
import base64
import json
import logging

import requests

from odoo import _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

CORREIOS_PROD_URL = "https://api.correios.com.br"
CORREIOS_HOMOLOG_URL = "https://apihom.correios.com.br"

TIMEOUT = 30


class CorreiosClient:
    """Stateless client for the Correios CWS API."""

    def __init__(
        self,
        usuario,
        codigo_acesso,
        cartao_postagem,
        environment="homologacao",
        token=None,
    ):
        self.usuario = usuario
        self.codigo_acesso = codigo_acesso
        self.cartao_postagem = cartao_postagem
        self.base_url = (
            CORREIOS_PROD_URL if environment == "producao" else CORREIOS_HOMOLOG_URL
        )
        self.token = token

    # ------------------------------------------------------------------
    # Infrastructure
    # ------------------------------------------------------------------
    def _headers(self):
        return {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": "Bearer %s" % (self.token or ""),
        }

    def _request(self, method, endpoint, payload=None, params=None):
        url = self.base_url + endpoint
        try:
            response = requests.request(
                method,
                url,
                headers=self._headers(),
                json=payload,
                params=params,
                timeout=TIMEOUT,
            )
        except requests.exceptions.RequestException as exc:
            raise UserError(_("Communication failure with Correios: %s") % exc) from exc

        if response.status_code in (200, 201):
            if not response.content:
                return {}
            try:
                return response.json()
            except json.JSONDecodeError:
                return {"raw": response.content}
        if response.status_code == 204:
            return {}

        # Try to extract a friendly error message.
        try:
            data = response.json()
            msgs = data.get("msgs") or [data.get("mensagem") or data.get("message")]
            detail = "; ".join(str(m) for m in msgs if m)
        except (ValueError, json.JSONDecodeError):
            detail = response.text[:500]
        raise UserError(
            _("Correios returned HTTP error %(code)s on %(endpoint)s:\n%(detail)s")
            % {
                "code": response.status_code,
                "endpoint": endpoint,
                "detail": detail,
            }
        )

    # ------------------------------------------------------------------
    # Authentication
    # ------------------------------------------------------------------
    def authenticate(self):
        """Generate a token scoped to the posting card.

        Returns the response dict, which contains ``token`` and ``expiraEm``.
        """
        credentials = f"{self.usuario}:{self.codigo_acesso}"
        auth = base64.b64encode(credentials.encode()).decode()
        url = self.base_url + "/token/v1/autentica/cartaopostagem"
        try:
            response = requests.post(
                url,
                headers={
                    "Content-Type": "application/json",
                    "Authorization": "Basic %s" % auth,
                },
                json={"numero": self.cartao_postagem},
                timeout=TIMEOUT,
            )
        except requests.exceptions.RequestException as exc:
            raise UserError(
                _("Failed to authenticate with Correios: %s") % exc
            ) from exc

        if response.status_code != 201:
            raise UserError(
                _("Correios authentication failed (HTTP %(code)s): %(body)s")
                % {"code": response.status_code, "body": response.text[:500]}
            )
        data = response.json()
        self.token = data.get("token")
        return data

    # ------------------------------------------------------------------
    # My Contract (cards and services) - API 566
    # ------------------------------------------------------------------
    def list_cards(self, cnpj, contrato):
        """List the posting cards of the contract."""
        endpoint = f"/meucontrato/v1/empresas/{cnpj}/contratos/{contrato}/cartoes"
        data = self._request("GET", endpoint, params={"size": 100})
        return data.get("itens", [])

    def list_services(self, cnpj, contrato, cartao):
        """List the services enabled on the posting card."""
        endpoint = (
            f"/meucontrato/v1/empresas/{cnpj}/contratos/{contrato}"
            f"/cartoes/{cartao}/servicos"
        )
        data = self._request("GET", endpoint, params={"size": 500})
        return data.get("itens", [])

    # ------------------------------------------------------------------
    # Price and Delivery time
    # ------------------------------------------------------------------
    def get_price(
        self,
        servico,
        cep_origem,
        cep_destino,
        peso_gramas,
        comprimento,
        largura,
        altura,
        formato="2",
        valor_declarado=None,
        servico_adicional_vd=None,
        nu_contrato=None,
        nu_dr=None,
    ):
        """API Price - GET /preco/v1/nacional/{coProduto}."""
        params = {
            "cepOrigem": cep_origem,
            "cepDestino": cep_destino,
            "psObjeto": str(int(peso_gramas)),
            "tpObjeto": formato,
        }
        # Dimensions are only required for box (2) and roll/cylinder (3);
        # for an envelope (1) Correios does not expect them.
        if formato in ("2", "3"):
            params.update(
                {
                    "comprimento": str(int(comprimento)),
                    "largura": str(int(largura)),
                    "altura": str(int(altura)),
                }
            )
        # Quote under the contract: nuContrato requires nuDR, otherwise the
        # price comes back as the over-the-counter tariff.
        if nu_contrato and nu_dr:
            params["nuContrato"] = nu_contrato
            params["nuDR"] = str(nu_dr)
        if valor_declarado and servico_adicional_vd:
            # Declared-value additional service (019 SEDEX / 064 PAC). The
            # code is supplied by the caller from the service configuration,
            # never derived from the product code prefix.
            params["servicosAdicionais"] = servico_adicional_vd
            params["vlDeclarado"] = ("%.2f" % valor_declarado).replace(".", ",")
        return self._request("GET", "/preco/v1/nacional/%s" % servico, params=params)

    def get_deadline(self, servico, cep_origem, cep_destino):
        """API Delivery time - GET /prazo/v1/nacional/{coProduto}."""
        params = {"cepOrigem": cep_origem, "cepDestino": cep_destino}
        return self._request("GET", "/prazo/v1/nacional/%s" % servico, params=params)

    # ------------------------------------------------------------------
    # Pre-posting (pré-postagem)
    # ------------------------------------------------------------------
    def create_prepostagem(self, payload):
        """POST /prepostagem/v1/prepostagens - returns id and codigoObjeto."""
        return self._request("POST", "/prepostagem/v1/prepostagens", payload)

    def cancel_prepostagem(self, prepostagem_id):
        """DELETE /prepostagem/v1/prepostagens/{id}."""
        return self._request(
            "DELETE", "/prepostagem/v1/prepostagens/%s" % prepostagem_id
        )

    # ------------------------------------------------------------------
    # Label
    # ------------------------------------------------------------------
    def request_label(
        self,
        codigos_objeto,
        id_correios,
        numero_cartao_postagem,
        tipo_rotulo="P",
        formato_rotulo="ET",
    ):
        """Request asynchronous generation of the PDF label.

        tipo_rotulo: P = standard | R = reduced
        formato_rotulo: ET = label | A4 = A4 sheet
        Returns ``idRecibo`` for later download.
        """
        payload = {
            "codigosObjeto": codigos_objeto,
            "idCorreios": id_correios,
            "numeroCartaoPostagem": numero_cartao_postagem,
            "tipoRotulo": tipo_rotulo,
            "formatoRotulo": formato_rotulo,
            "imprimeRemetente": "S",
        }
        return self._request(
            "POST",
            "/prepostagem/v1/prepostagens/rotulo/assincrono/pdf",
            payload,
        )

    def download_label(self, id_recibo):
        """Download the generated label.

        Returns a dict with ``dados`` (PDF in base64) and ``nome``. It may
        return a "still processing" message when the label is not ready yet.
        """
        return self._request(
            "GET",
            "/prepostagem/v1/prepostagens/rotulo/download/assincrono/%s" % id_recibo,
        )
