# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
import logging
import pprint

import requests

from odoo import _, fields, models
from odoo.exceptions import ValidationError

from .. import const
from ..utils import redact_payload

_logger = logging.getLogger(__name__)


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    code = fields.Selection(
        selection_add=[("cielo", "Cielo")], ondelete={"cielo": "set default"}
    )
    cielo_merchant_id = fields.Char(
        string="Cielo Merchant ID",
        help="The store identifier provided by Cielo, in the GUID format.",
        required_if_provider="cielo",
        groups="base.group_system",
    )
    cielo_merchant_key = fields.Char(
        help="The authentication key provided by Cielo, 40 characters long.",
        required_if_provider="cielo",
        groups="base.group_system",
    )
    cielo_soft_descriptor = fields.Char(
        help="The name that appears on the credit card statement of the customer. "
        "Cielo limits it to 13 characters.",
    )
    cielo_3ds_mode = fields.Selection(
        selection=[
            ("disabled", "Disabled"),
            ("optional", "Authenticate when possible"),
            ("required", "Required"),
        ],
        string="Cielo 3DS Authentication",
        default="disabled",
        required=True,
        help="Disabled: the card is sent for authorization as is. Authenticate "
        "when possible: the payer goes through the 3DS challenge when the issuer "
        "asks for it, and the payment goes on without it when the card cannot be "
        "authenticated (the chargeback risk stays with the store). Required: a "
        "card payment is only sent for authorization if 3DS authenticated it.",
    )
    cielo_3ds_client_id = fields.Char(
        string="Cielo 3DS Client Id",
        help="ClientId of the 3DS credentials, obtained on the Cielo site.",
        groups="base.group_system",
    )
    cielo_3ds_client_secret = fields.Char(
        string="Cielo 3DS Client Secret",
        help="ClientSecret of the 3DS credentials, obtained on the Cielo site.",
        groups="base.group_system",
    )
    cielo_establishment_code = fields.Char(
        help="The code (EC) of the store at Cielo, 10 digits. Sent to the 3DS "
        "service when the access token is created.",
    )
    cielo_merchant_name = fields.Char(
        help="The name of the store as registered at Cielo, up to 25 "
        "characters. Defaults to the name of the company.",
    )
    cielo_mcc = fields.Char(
        string="Cielo MCC",
        size=4,
        help="The merchant category code registered at Cielo, 4 digits.",
    )
    cielo_pix_provider = fields.Selection(
        selection=[
            ("Cielo2", "Cielo2 (new integration)"),
            ("Cielo30", "Cielo30"),
            ("Bradesco2", "Bradesco2"),
            ("BancoDoBrasil3", "Banco do Brasil 3"),
        ],
        default="Cielo2",
        help="The Pix modality active for the CNPJ at Cielo.",
    )
    cielo_pix_expiration = fields.Integer(
        string="Cielo Pix Validity (minutes)",
        default=1440,
        help="How long the QR code of the checkout stays valid. Cielo accepts at "
        "most 24 hours (1440 minutes).",
    )
    cielo_boleto_provider = fields.Selection(
        selection=[("Bradesco2", "Bradesco"), ("BancoDoBrasil3", "Banco do Brasil")],
        string="Cielo Boleto Bank",
        default="Bradesco2",
    )
    cielo_boleto_days = fields.Integer(
        string="Cielo Boleto Validity (days)",
        default=3,
        help="Days until the due date of a boleto issued at the checkout.",
    )
    cielo_boleto_instructions = fields.Char(
        help="Text printed on the boleto, up to 255 characters.",
    )
    cielo_invoice_charge = fields.Selection(
        selection=[("boleto", "Boleto"), ("pix", "Pix")],
        string="Cielo Invoice Installments Charged By",
        default="boleto",
        required=True,
        help="What this provider issues for each installment of an invoice whose "
        "payment mode generates the charges on posting. A Pix QR code lives 24 "
        "hours at most.",
    )

    # === COMPUTE METHODS === #

    def _compute_feature_support_fields(self):
        """Override of `payment` to enable additional features."""
        res = super()._compute_feature_support_fields()
        self.filtered(lambda p: p.code == "cielo").update(
            {
                "support_manual_capture": "full_only",
                "support_refund": "partial",
                "support_tokenization": True,
                "support_installments": True,
            }
        )
        return res

    # === BUSINESS METHODS === #

    def _get_supported_currencies(self):
        """Override of `payment` to return the supported currencies."""
        supported_currencies = super()._get_supported_currencies()
        if self.code == "cielo":
            supported_currencies = supported_currencies.filtered(
                lambda c: c.name in const.SUPPORTED_CURRENCIES
            )
        return supported_currencies

    def _get_default_payment_method_codes(self):
        """Override of `payment` to return the default payment method codes."""
        default_codes = super()._get_default_payment_method_codes()
        if self.code != "cielo":
            return default_codes
        return const.DEFAULT_PAYMENT_METHOD_CODES

    def _get_validation_amount(self):
        """Override of `payment`: Cielo denies authorizations of a zero amount.

        Tokens are validated with the smallest amount the acquirer accepts, and
        the authorization is voided right away.
        """
        res = super()._get_validation_amount()
        if self.code != "cielo":
            return res
        return 1.0

    def _cielo_environment(self):
        self.ensure_one()
        return "prod" if self.state == "enabled" else "test"

    def _cielo_get_api_url(self, query=False):
        """Return the base URL of the Cielo API for the state of the provider."""
        self.ensure_one()
        return const.API_URLS[self._cielo_environment()][
            "query" if query else "transaction"
        ]

    def _cielo_get_api_headers(self):
        """Return the headers required by every call to the Cielo API.

        :raise ValidationError: If the credentials of the provider are missing.
        """
        self.ensure_one()
        provider_sudo = self.sudo()
        if not provider_sudo.cielo_merchant_id or not provider_sudo.cielo_merchant_key:
            raise ValidationError(
                _("Cielo: The merchant credentials are not configured.")
            )
        return {
            "MerchantId": provider_sudo.cielo_merchant_id,
            "MerchantKey": provider_sudo.cielo_merchant_key,
            "Content-Type": "application/json",
        }

    def _cielo_make_request(self, endpoint, payload=None, method="POST", query=False):
        """Make a request to the Cielo API at the specified endpoint.

        :return: The JSON-formatted content of the response.
        :rtype: dict
        :raise ValidationError: If an HTTP error occurs.
        """
        self.ensure_one()

        url = f"{self._cielo_get_api_url(query=query)}/{endpoint.strip('/')}"
        try:
            response = requests.request(
                method,
                url,
                json=payload,
                headers=self._cielo_get_api_headers(),
                timeout=60,
            )
            try:
                response.raise_for_status()
            except requests.exceptions.HTTPError:
                # The payload carries the card details: never log it as is.
                _logger.exception(
                    "invalid API request at %s with data:\n%s\nresponse status: %s",
                    url,
                    pprint.pformat(redact_payload(payload)),
                    response.status_code,
                )
                raise ValidationError(
                    _(
                        "Cielo: The communication with the API failed. Cielo gave "
                        "us the following information: %s",
                        self._cielo_get_error_message(response),
                    )
                ) from None
        except requests.exceptions.RequestException:
            _logger.exception("unable to reach endpoint at %s", url)
            raise ValidationError(
                _("Cielo: Could not establish the connection to the API.")
            ) from None

        return self._cielo_parse_response(response)

    def _cielo_parse_response(self, response):
        if not response.content:  # Cielo answers with an empty body on some calls.
            return {}
        try:
            return response.json()
        except ValueError:
            _logger.exception(
                "the API answered with a non-JSON body of %s bytes and status %s",
                len(response.content),
                response.status_code,
            )
            raise ValidationError(
                _("Cielo: The API answered with an unexpected response.")
            ) from None

    def _cielo_get_error_message(self, response):
        """Return a human readable message out of an error response of Cielo.

        Errors are a list of ``{"Code": ..., "Message": ...}``, but the API also
        answers with plain text on some infrastructure errors.
        """
        if not response.content:
            # The authentication errors come without a body.
            if response.status_code == 401:
                return self.env._(
                    "HTTP 401, the Merchant ID or the Merchant Key were refused "
                    "(sandbox credentials of the sandbox environment, production "
                    "ones of production)."
                )
            return f"HTTP {response.status_code}"
        try:
            content = response.json()
        except ValueError:
            # A body that is not JSON may be echoing back the request, card
            # details included, so only its beginning is reported.
            return response.text[:200]
        if isinstance(content, list):
            return " ".join(
                f"{error.get('Code')}: {error.get('Message')}"
                for error in content
                if isinstance(error, dict)
            )
        return str(content)

    def _cielo_get_payment(self, payment_id):
        """Query a payment on Cielo (the notification carries only its id)."""
        self.ensure_one()
        return self._cielo_make_request(
            f"/1/sales/{payment_id}", method="GET", query=True
        )

    # === 3DS === #

    def _cielo_3ds_enabled(self):
        self.ensure_one()
        return self.cielo_3ds_mode != "disabled"

    def _cielo_get_inline_form_values(self):
        """Return the values the inline form needs, serialized for the browser."""
        self.ensure_one()
        return json.dumps(
            {
                "three_ds": self._cielo_3ds_enabled(),
                "three_ds_required": self.cielo_3ds_mode == "required",
            }
        )

    def _cielo_get_3ds_access_token(self):
        """Create the access token the 3DS script of the browser needs.

        A token takes at most ten initializations of the script: one is created
        for each load of the checkout.

        :raise ValidationError: If the 3DS credentials are missing or refused.
        """
        self.ensure_one()
        provider_sudo = self.sudo()
        client_id = provider_sudo.cielo_3ds_client_id
        client_secret = provider_sudo.cielo_3ds_client_secret
        if not (client_id and client_secret and provider_sudo.cielo_establishment_code):
            raise ValidationError(
                _("Cielo: The 3DS credentials and the establishment code are missing.")
            )
        url = const.MPI_URLS[self._cielo_environment()]["token"]
        payload = {
            "EstablishmentCode": provider_sudo.cielo_establishment_code,
            "MerchantName": (
                provider_sudo.cielo_merchant_name or self.company_id.name or ""
            )[:25],
            "MCC": provider_sudo.cielo_mcc or "",
        }
        try:
            response = requests.post(
                url,
                json=payload,
                auth=(client_id, client_secret),
                timeout=60,
            )
            response.raise_for_status()
            access_token = response.json().get("access_token")
        except (requests.exceptions.RequestException, ValueError):
            _logger.exception(
                "unable to create a 3DS access token, payload:\n%s",
                pprint.pformat(redact_payload(payload)),
            )
            raise ValidationError(
                _("Cielo: Could not create the 3DS access token.")
            ) from None
        if not access_token:
            raise ValidationError(_("Cielo: The 3DS service gave no access token."))
        return access_token
