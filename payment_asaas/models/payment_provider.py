# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import pprint

import requests

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from .. import const
from ..utils import digits, redact_for_log

_logger = logging.getLogger(__name__)


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    code = fields.Selection(
        selection_add=[("asaas", "Asaas")], ondelete={"asaas": "set default"}
    )
    asaas_api_key = fields.Char(
        string="Asaas API Key",
        help="The API key generated in the Asaas panel. Sandbox and production "
        "accounts are independent and have different keys.",
        required_if_provider="asaas",
        groups="base.group_system",
    )
    asaas_webhook_token = fields.Char(
        help="The authentication token registered in the Asaas webhook. Asaas "
        "sends it in the asaas-access-token header and notifications without it "
        "are refused.",
        required_if_provider="asaas",
        groups="base.group_system",
    )
    asaas_three_ds = fields.Boolean(
        string="Asaas 3D Secure",
        default=True,
        help="Authenticate card payments with the issuing bank (3D Secure). Asaas "
        "enables it per production account on request; untick it while it is "
        "not enabled.",
    )
    asaas_webhook_url = fields.Char(
        string="Asaas Webhook URL", compute="_compute_asaas_webhook_url"
    )

    # === COMPUTE METHODS === #

    def _compute_asaas_webhook_url(self):
        for provider in self:
            provider.asaas_webhook_url = (
                provider.get_base_url() + "/payment/asaas/webhook"
                if provider.code == "asaas"
                else False
            )

    def _compute_feature_support_fields(self):
        """Override of `payment` to enable the features of the provider."""
        res = super()._compute_feature_support_fields()
        self.filtered(lambda p: p.code == "asaas").update(
            {
                "support_manual_capture": "full_only",
                "support_refund": "partial",
                "support_tokenization": True,
                "support_installments": True,
            }
        )
        return res

    # === BUSINESS METHODS === #

    @api.model
    def _get_compatible_providers(self, *args, is_validation=False, **kwargs):
        """Override of `payment`: a card is only saved by paying with it."""
        providers = super()._get_compatible_providers(
            *args, is_validation=is_validation, **kwargs
        )
        if is_validation:
            providers = providers.filtered(lambda p: p.code != "asaas")
        return providers

    def _get_supported_currencies(self):
        """Override of `payment` to limit the supported currencies to BRL."""
        supported_currencies = super()._get_supported_currencies()
        if self.code == "asaas":
            supported_currencies = supported_currencies.filtered(
                lambda c: c.name == "BRL"
            )
        return supported_currencies

    def _get_default_payment_method_codes(self):
        """Override of `payment` to return the default payment method codes."""
        default_codes = super()._get_default_payment_method_codes()
        if self.code != "asaas":
            return default_codes
        return const.DEFAULT_PAYMENT_METHOD_CODES

    def _asaas_get_api_url(self):
        self.ensure_one()
        if self.state == "enabled":
            return const.API_URL_PRODUCTION
        return const.API_URL_SANDBOX

    def _asaas_make_request(self, endpoint, payload=None, method="POST", params=None):
        """Make a request to the Asaas API and return its JSON content.

        Note: `self.ensure_one()`

        :param str endpoint: The endpoint, such as `/payments`.
        :param dict payload: The JSON body of the request.
        :param str method: The HTTP method.
        :param dict params: The query string of the request.
        :return: The JSON content of the response.
        :rtype: dict
        :raise ValidationError: If the API cannot be reached or refuses the request.
        """
        self.ensure_one()
        url = self._asaas_get_api_url() + endpoint
        headers = {
            "access_token": self.sudo().asaas_api_key,
            "User-Agent": const.USER_AGENT,
            "Content-Type": "application/json",
        }
        _logger.info(
            "Asaas request %s %s:\n%s",
            method,
            endpoint,
            pprint.pformat(redact_for_log(payload or params or {})),
        )
        try:
            response = requests.request(
                method,
                url,
                json=payload,
                params=params,
                headers=headers,
                timeout=const.REQUEST_TIMEOUT,
            )
        except requests.exceptions.RequestException as error:
            _logger.warning("Unable to reach Asaas at %s: %s", url, error)
            raise ValidationError(
                _("Asaas: Could not establish the connection to the API.")
            ) from error
        try:
            content = response.json()
        except ValueError:
            content = {}
        _logger.info(
            "Asaas response %s %s:\n%s",
            response.status_code,
            endpoint,
            pprint.pformat(redact_for_log(content)),
        )
        if not response.ok:
            raise ValidationError(
                _("Asaas: %s", self._asaas_get_error_message(content))
            )
        return content

    @api.model
    def _asaas_get_error_message(self, content):
        errors = content.get("errors") if isinstance(content, dict) else None
        details = "; ".join(
            error.get("description") or error.get("code") or ""
            for error in errors or []
            if isinstance(error, dict)
        )
        return details or _("The communication with the API failed.")

    def _asaas_get_or_create_customer(self, payer):
        """Return the id of the Asaas customer of a payer.

        Asaas does not deduplicate customers: the payer is looked up by document
        before it is created, like the brbank adapter does.

        :param dict payer: The payer, as `res.partner._l10n_br_payment_payer_data`
                           returns it.
        :return: The id of the customer.
        :rtype: str
        """
        self.ensure_one()
        found = self._asaas_make_request(
            "/customers",
            method="GET",
            params={"cpfCnpj": payer["document"], "limit": 1},
        )
        customers = found.get("data") or []
        if customers and customers[0].get("id"):
            return customers[0]["id"]
        address = payer["address"]
        values = {
            "name": payer["name"],
            "cpfCnpj": payer["document"],
            "email": payer["email"],
            "postalCode": address["zip"],
            "address": address["street"],
            "addressNumber": address["number"],
            "complement": address["complement"],
            "province": address["district"],
            "notificationDisabled": True,
        }
        values = {key: value for key, value in values.items() if value}
        phone = digits(payer["phone"]["area_code"] + payer["phone"]["number"])
        if phone:
            values["mobilePhone"] = phone
        created = self._asaas_make_request("/customers", payload=values)
        if not created.get("id"):
            raise ValidationError(_("Asaas: The customer could not be registered."))
        return created["id"]
