# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import hashlib
import hmac
import logging
import pprint

import requests

from odoo import _, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.l10n_br_payment_gateway.utils import redact

from ..const import (
    API_URLS,
    DEFAULT_PAYMENT_METHOD_CODES,
    PAGSEGURO,
    SDK_API_URLS,
    SDK_ENVS,
    SUPPORTED_CURRENCIES,
    THREEDS_MODES,
)

_logger = logging.getLogger(__name__)


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    code = fields.Selection(
        selection_add=[(PAGSEGURO, "PagBank (PagSeguro)")],
        ondelete={PAGSEGURO: "set default"},
    )
    pagseguro_token = fields.Char(
        string="PagBank API Token",
        help="The token of the PagBank account (Vendas Online > Integracoes > Token). "
        "It also signs the notifications PagBank sends to the webhook.",
        required_if_provider=PAGSEGURO,
        groups="base.group_system",
    )
    pagseguro_public_key = fields.Char(
        string="PagBank Card Public Key",
        readonly=True,
        copy=False,
        groups="base.group_system",
        help="Public key the browser uses to encrypt the card. Read from PagBank at "
        "the first payment and kept.",
    )
    pagseguro_soft_descriptor = fields.Char(
        string="PagBank Soft Descriptor",
        help="Name on the card statement of the payer. PagBank limits it to 17 "
        "characters.",
    )
    pagseguro_3ds = fields.Selection(
        selection=THREEDS_MODES,
        string="PagBank 3D Secure",
        default="disabled",
        required=True,
        help="Authentication of the card holder by the PagBank SDK (the account "
        "needs 3DS enabled by PagBank).\n"
        "When the issuer supports it: the payer is authenticated if possible and "
        "the payment goes on if not.\n"
        "Required: a card that is not authenticated is refused.",
    )
    pagseguro_pix_expiration = fields.Integer(
        string="PagBank Pix Validity (minutes)",
        default=1440,
        help="How long a Pix QR code of the checkout can be paid.",
    )
    pagseguro_boleto_days = fields.Integer(
        string="PagBank Boleto Due Days",
        default=3,
        help="Days from the checkout to the due date of a boleto.",
    )
    pagseguro_boleto_expiration_days = fields.Integer(
        string="PagBank Boleto Expiration Days",
        default=30,
        help="`days_until_expiration` of the boleto sent to PagBank.",
    )
    pagseguro_installment_method = fields.Selection(
        selection=[("boleto", "Boleto"), ("pix", "Pix")],
        string="PagBank Invoice Installments",
        default="boleto",
        required=True,
        help="What each installment of an invoice is charged with when the payment "
        "mode of the invoice uses this provider and issues the charges on posting.",
    )

    # === CRUD METHODS === #

    def write(self, values):
        if {"pagseguro_token", "state"} & set(
            values
        ) and "pagseguro_public_key" not in (values):
            # The key belongs to the account and the environment.
            values = dict(values, pagseguro_public_key=False)
        return super().write(values)

    # === COMPUTE METHODS === #

    def _compute_feature_support_fields(self):
        """Override of `payment` to enable the features of PagBank."""
        res = super()._compute_feature_support_fields()
        self.filtered(lambda p: p.code == PAGSEGURO).update(
            {
                "support_manual_capture": "full_only",
                "support_refund": "partial",
                "support_installments": True,
            }
        )
        return res

    # === BUSINESS METHODS === #

    def _get_supported_currencies(self):
        """Override of `payment` to return BRL only."""
        supported_currencies = super()._get_supported_currencies()
        if self.code == PAGSEGURO:
            supported_currencies = supported_currencies.filtered(
                lambda c: c.name in SUPPORTED_CURRENCIES
            )
        return supported_currencies

    def _get_default_payment_method_codes(self):
        """Override of `payment` to return the default payment method codes."""
        default_codes = super()._get_default_payment_method_codes()
        if self.code != PAGSEGURO:
            return default_codes
        return DEFAULT_PAYMENT_METHOD_CODES

    def _pagseguro_state_key(self):
        self.ensure_one()
        return "enabled" if self.state == "enabled" else "test"

    def _pagseguro_get_api_url(self):
        self.ensure_one()
        return API_URLS[self._pagseguro_state_key()]

    def _pagseguro_get_sdk_env(self):
        self.ensure_one()
        return SDK_ENVS[self._pagseguro_state_key()]

    def _pagseguro_get_webhook_url(self):
        """URL PagBank notifies, or None: it only notifies https addresses."""
        self.ensure_one()
        url = f"{self.get_base_url()}/payment/pagseguro/webhook"
        return url if url.startswith("https://") else None

    def _pagseguro_get_api_headers(self):
        self.ensure_one()
        token = self.sudo().pagseguro_token
        if not token:
            raise ValidationError(_("PagSeguro: The API token is not configured."))
        return {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "x-api-version": "4.0",
        }

    def _pagseguro_make_request(
        self, endpoint, payload=None, method="POST", base_url=None
    ):
        """Make a request to the PagBank API.

        :param str endpoint: The endpoint to be reached by the request.
        :param dict payload: The payload of the request.
        :param str method: The HTTP method of the request.
        :param str base_url: Another host than the API one (the SDK session).
        :return: The JSON content of the response.
        :rtype: dict
        :raise ValidationError: If the request fails.
        """
        self.ensure_one()
        url = f"{base_url or self._pagseguro_get_api_url()}/{endpoint.strip('/')}"
        try:
            response = requests.request(
                method,
                url,
                json=payload,
                headers=self._pagseguro_get_api_headers(),
                timeout=60,
            )
        except requests.exceptions.RequestException:
            _logger.exception("unable to reach endpoint at %s", url)
            raise ValidationError(
                _("PagSeguro: Could not establish the connection to the API.")
            ) from None
        if not response.ok:
            # The payload carries documents and the encrypted card.
            _logger.error(
                "invalid API request at %s with data:\n%s\nresponse status: %s",
                url,
                pprint.pformat(redact(payload)),
                response.status_code,
            )
            raise ValidationError(
                _(
                    "PagSeguro: The communication with the API failed. "
                    "PagBank gave us the following information: %s",
                    self._pagseguro_get_error_message(response),
                )
            )
        if not response.content:
            return {}
        try:
            return response.json()
        except ValueError:
            _logger.error(
                "the API answered with a non-JSON body of %s bytes and status %s",
                len(response.content),
                response.status_code,
            )
            raise ValidationError(
                _("PagSeguro: The API answered with an unexpected response.")
            ) from None

    @staticmethod
    def _pagseguro_get_error_message(response):
        """Errors come in `error_messages`, each with a code, a description and the
        parameter at fault."""
        try:
            content = response.json()
        except ValueError:
            # A body that is not JSON may be echoing the request back.
            return f"HTTP {response.status_code}"
        errors = (
            (content or {}).get("error_messages") if isinstance(content, dict) else None
        )
        if not errors:
            return f"HTTP {response.status_code}"
        return " ".join(
            f"{error.get('code') or error.get('error')}: {error.get('description')} "
            f"({error.get('parameter_name')})"
            for error in errors
            if isinstance(error, dict)
        )

    def _pagseguro_get_public_key(self):
        """Return the public key the browser encrypts the card with."""
        self.ensure_one()
        provider = self.sudo()
        if not provider.pagseguro_public_key:
            try:
                content = provider._pagseguro_make_request(
                    "/public-keys/card", method="GET"
                )
            except ValidationError:
                content = provider._pagseguro_make_request(
                    "/public-keys", {"type": "card"}
                )
            public_key = content.get("public_key")
            if not public_key:
                raise ValidationError(_("PagSeguro: No public key was returned."))
            provider.pagseguro_public_key = public_key
        return provider.pagseguro_public_key

    def _pagseguro_create_3ds_session(self):
        """Return a session of the 3D Secure SDK, valid for 30 minutes."""
        self.ensure_one()
        content = self._pagseguro_make_request(
            "/checkout-sdk/sessions",
            method="POST",
            base_url=SDK_API_URLS[self._pagseguro_state_key()],
        )
        session = content.get("session")
        if not session:
            raise ValidationError(_("PagSeguro: No 3D Secure session was returned."))
        return session

    def _pagseguro_check_signature(self, raw_body, signature):
        """Whether `signature` is the SHA-256 of `{token}-{payload}`, as PagBank
        signs the notifications (`x-authenticity-token` header)."""
        self.ensure_one()
        token = self.sudo().pagseguro_token
        if not token or not signature:
            return False
        expected = hashlib.sha256(f"{token}-{raw_body}".encode()).hexdigest()
        return hmac.compare_digest(expected, signature.strip().lower())
