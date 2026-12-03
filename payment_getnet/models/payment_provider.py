# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import pprint
import time

import requests

from odoo import _, fields, models

from .. import const
from ..utils import GetnetApiError, error_message, redact_getnet

_logger = logging.getLogger(__name__)

# Access tokens by (client id, host): the OAuth token lives for an hour.
_ACCESS_TOKENS = {}


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    code = fields.Selection(
        selection_add=[("getnet", "Getnet")], ondelete={"getnet": "set default"}
    )
    getnet_client_id = fields.Char(
        string="Getnet Client ID",
        required_if_provider="getnet",
        groups="base.group_system",
    )
    getnet_client_secret = fields.Char(
        required_if_provider="getnet",
        groups="base.group_system",
    )
    getnet_seller_id = fields.Char(
        string="Getnet Seller ID", required_if_provider="getnet"
    )
    getnet_soft_descriptor = fields.Char(
        string="Getnet Statement Descriptor",
        size=22,
        help="Text printed on the card statement of the payer.",
    )
    getnet_boleto_days = fields.Integer(
        string="Getnet Boleto Due Days",
        default=3,
        help="Days between the checkout and the due date of a boleto.",
    )
    getnet_pix_expiration = fields.Integer(
        string="Getnet Pix Validity (minutes)",
        default=30,
        help="Minutes the Pix QR code of the checkout stays valid.",
    )
    getnet_invoice_charge = fields.Selection(
        selection=[("boleto", "Boleto"), ("pix", "Pix")],
        default="boleto",
        required=True,
        help="What is issued for each installment of an invoice posted with a "
        "payment mode of this provider.",
    )
    getnet_confirm_notifications = fields.Boolean(
        help="Ask Getnet for the payment before believing a notification. The "
        "notification of Getnet carries no signature, so this protects against a "
        "forged one. Not validated in the sandbox.",
    )
    getnet_3ds_script_url = fields.Char(
        string="Getnet 3DS Script URL",
        help="Address of the getnet_3ds.js file that Getnet gives to the "
        "merchant. Empty: the card is sent without a 3DS authentication.",
    )
    getnet_3ds_backend_url = fields.Char(
        string="Getnet 3DS Back-end URL",
        help="Address of the merchant service that answers the 3DS script "
        "(gn3ds_merchantBackEndUrl of the Getnet manual).",
    )

    # === COMPUTE METHODS === #

    def _compute_feature_support_fields(self):
        """Override of `payment` to enable additional features."""
        res = super()._compute_feature_support_fields()
        self.filtered(lambda p: p.code == "getnet").update(
            {
                "support_installments": True,
                "support_manual_capture": "full_only",
                "support_refund": "full_only",
                "support_tokenization": False,
            }
        )
        return res

    # === BUSINESS METHODS === #

    def _get_supported_currencies(self):
        """Override of `payment`: Getnet charges in reais only."""
        supported = super()._get_supported_currencies()
        if self.code != "getnet":
            return supported
        return supported.filtered(lambda c: c.name == "BRL")

    def _get_default_payment_method_codes(self):
        """Override of `payment` to return the default payment method codes."""
        default_codes = super()._get_default_payment_method_codes()
        if self.code != "getnet":
            return default_codes
        return const.DEFAULT_PAYMENT_METHOD_CODES

    def _getnet_get_base_url(self):
        self.ensure_one()
        return const.API_URLS["enabled" if self.state == "enabled" else "test"]

    def _getnet_get_access_token(self, force=False):
        """OAuth2 client credentials token, kept until it expires."""
        self.ensure_one()
        provider = self.sudo()
        base_url = provider._getnet_get_base_url()
        key = (provider.getnet_client_id, base_url)
        cached = _ACCESS_TOKENS.get(key)
        if cached and cached[1] > time.time() and not force:
            return cached[0]
        try:
            response = requests.request(
                "POST",
                base_url + const.AUTH_PATH,
                data={"scope": "oob", "grant_type": "client_credentials"},
                auth=(provider.getnet_client_id, provider.getnet_client_secret),
                headers={"seller_id": provider.getnet_seller_id or ""},
                timeout=const.TIMEOUT,
            )
            body = response.json() if response.content else {}
        except (requests.exceptions.RequestException, ValueError) as error:
            _logger.warning("Getnet: the authentication failed: %s", error)
            raise GetnetApiError(
                _("Getnet: could not authenticate, try again later.")
            ) from error
        token = body.get("access_token")
        if response.status_code != 200 or not token:
            _logger.warning("Getnet: authentication refused (%s)", response.status_code)
            raise GetnetApiError(
                _("Getnet: the credentials of the provider were refused."),
                status_code=response.status_code,
            )
        expires_in = int(body.get("expires_in") or 3600)
        _ACCESS_TOKENS[key] = (token, time.time() + max(expires_in - 60, 0))
        return token

    def _getnet_make_request(
        self, endpoint, payload=None, method="POST", headers=None, raw=False
    ):
        """Send a request to Getnet and return the JSON answer.

        :param str endpoint: Path of the API, with the leading slash.
        :param dict payload: The JSON body.
        :param bool raw: Return the response itself (PDF, HTML) and not the JSON.
        :raise GetnetApiError: The gateway refused the request or is unreachable.
        """
        self.ensure_one()
        provider = self.sudo()
        url = provider._getnet_get_base_url() + endpoint
        _logger.info(
            "Getnet: %s %s\n%s",
            method,
            endpoint,
            pprint.pformat(redact_getnet(payload)),
        )
        for attempt in (0, 1):
            token = provider._getnet_get_access_token(force=bool(attempt))
            request_headers = {
                "Authorization": f"Bearer {token}",
                "seller_id": provider.getnet_seller_id or "",
                "Content-Type": "application/json",
                **(headers or {}),
            }
            try:
                response = requests.request(
                    method,
                    url,
                    json=payload,
                    headers=request_headers,
                    timeout=const.TIMEOUT,
                )
            except requests.exceptions.RequestException as error:
                _logger.warning("Getnet: %s %s failed: %s", method, endpoint, error)
                raise GetnetApiError(
                    _("Getnet: could not establish the connection, try again later.")
                ) from error
            if response.status_code != 401 or attempt:
                break
        if raw and response.status_code < 400:
            return response
        try:
            body = response.json()
        except ValueError:
            body = {}
        _logger.info(
            "Getnet: answer %s of %s\n%s",
            response.status_code,
            endpoint,
            pprint.pformat(redact_getnet(body)),
        )
        if response.status_code >= 400:
            message = error_message(body) or _(
                "Getnet: the request was refused (HTTP %s).", response.status_code
            )
            raise GetnetApiError(
                message, status_code=response.status_code, payload=body
            )
        return body

    def _getnet_tokenize(self, card_number, customer_id):
        """Exchange the card number for the number token of Getnet. The number
        goes through the server only here, and never to the log or the database."""
        self.ensure_one()
        body = self._getnet_make_request(
            const.TOKEN_PATH,
            payload={"card_number": card_number, "customer_id": customer_id},
        )
        number_token = body.get("number_token")
        if not number_token:
            raise GetnetApiError(_("Getnet: the card could not be tokenized."))
        return number_token

    def _getnet_fetch_payment(self, payment_id):
        """The payment as Getnet knows it (path not validated in the sandbox)."""
        self.ensure_one()
        return self._getnet_make_request(
            const.PAYMENT_PATH.format(payment_id), method="GET"
        )
