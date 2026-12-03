# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import base64
import copy
import logging
import pprint
import threading
import time

import requests

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.l10n_br_payment_gateway.utils import redact

from .. import const

_logger = logging.getLogger(__name__)

# Keys the generic `redact` does not know: names of the Rede API.
REDE_DROPPED_KEYS = {
    "cardholdername",
    "emailaddress",
    "phonenumber",
    "postalcode",
    "ipaddress",
    "useragent",
    "qrcodedata",
    "qrcodeimage",
}

# Access tokens by (database, provider id, client id): (token, expiry as monotonic).
_TOKEN_CACHE = {}
_TOKEN_LOCK = threading.Lock()


def rede_redact(data):
    """Return a copy of `data` safe for the log (card, payer and Pix data hidden)."""
    return redact(_hide_keys(copy.deepcopy(data)))


def _hide_keys(data):
    if isinstance(data, dict):
        return {
            key: "***" if str(key).lower() in REDE_DROPPED_KEYS else _hide_keys(value)
            for key, value in data.items()
        }
    if isinstance(data, list):
        return [_hide_keys(value) for value in data]
    return data


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    code = fields.Selection(
        selection_add=[("rede", "Rede")], ondelete={"rede": "set default"}
    )
    rede_pv = fields.Char(
        string="Rede PV (Affiliation)",
        help="Establishment code of the Rede account (the OAuth client id).",
        required_if_provider="rede",
        groups="base.group_system",
    )
    rede_integration_key = fields.Char(
        string="Rede Integration Key (client secret)",
        help="Integration key generated on the Use Rede portal, menu Para vender > "
        "e-commerce > Chave de integracao (the OAuth client secret).",
        required_if_provider="rede",
        groups="base.group_system",
    )
    rede_soft_descriptor = fields.Char(
        string="Rede Soft Descriptor (statement text)",
        size=const.MAX_SOFT_DESCRIPTOR_SIZE,
        help="Text printed on the card statement of the payer.",
    )
    rede_reference_prefix = fields.Char(
        string="Rede Reference Prefix (order code)",
        default="ODOO",
        size=6,
        help="Letters and digits put before the transaction number in the order code "
        "sent to Rede (16 characters at most). Use a different prefix for each "
        "database that shares the same PV.",
    )
    rede_three_d_secure = fields.Selection(
        selection=[
            ("off", "Off"),
            ("optional", "On, go on without it when it fails"),
            ("required", "On, decline when it fails"),
        ],
        string="Rede 3D Secure",
        default="off",
        required=True,
        help="Authentication of the cardholder by the issuer. The service must be "
        "hired on the Use Rede portal (Para vender > e-commerce > 3DS).",
    )
    rede_pix_expiration_minutes = fields.Integer(
        string="Rede Pix Validity (minutes)",
        default=1440,
        help="How long the Pix QR code can be paid. Rede accepts up to 15 days.",
    )
    rede_webhook_token = fields.Char(
        string="Rede Webhook Token (Pix)",
        help="Optional. When filled, the Pix notifications must send it in the "
        "Authorization header.",
        groups="base.group_system",
    )
    rede_webhook_url = fields.Char(
        string="Rede Webhook URL", compute="_compute_rede_webhook_url"
    )

    _sql_constraints = [
        (
            "rede_pix_expiration_range",
            "CHECK(rede_pix_expiration_minutes BETWEEN 1 AND 21600)",
            "The validity of the Pix must be between one minute and 15 days.",
        ),
    ]

    # === COMPUTE METHODS === #

    def _compute_rede_webhook_url(self):
        base_url = self.get_base_url()
        for provider in self:
            provider.rede_webhook_url = f"{base_url}/payment/rede/webhook"

    def _compute_feature_support_fields(self):
        """Override of `payment` to enable the features the Rede API offers."""
        res = super()._compute_feature_support_fields()
        self.filtered(lambda p: p.code == "rede").update(
            {
                "support_installments": True,
                "support_manual_capture": "full_only",
                "support_refund": "partial",
            }
        )
        return res

    # === CONSTRAINT METHODS === #

    @api.constrains("rede_reference_prefix")
    def _check_rede_reference_prefix(self):
        for provider in self.filtered("rede_reference_prefix"):
            if not provider.rede_reference_prefix.isalnum():
                raise ValidationError(
                    _("The reference prefix of Rede takes letters and digits only.")
                )

    # === BUSINESS METHODS === #

    def _get_supported_currencies(self):
        """Override of `payment` to return the supported currencies."""
        supported_currencies = super()._get_supported_currencies()
        if self.code == "rede":
            supported_currencies = supported_currencies.filtered(
                lambda c: c.name in const.SUPPORTED_CURRENCIES
            )
        return supported_currencies

    def _get_default_payment_method_codes(self):
        """Override of `payment` to return the default payment method codes."""
        default_codes = super()._get_default_payment_method_codes()
        if self.code != "rede":
            return default_codes
        return const.DEFAULT_PAYMENT_METHOD_CODES

    def _should_build_inline_form(self, is_validation=False):
        """Override of `payment`: the card is typed in the form of the provider."""
        if self.code != "rede":
            return super()._should_build_inline_form(is_validation=is_validation)
        return not is_validation

    def _rede_environment(self):
        """The key of the API and token URLs: `enabled` is the production."""
        self.ensure_one()
        return "enabled" if self.state == "enabled" else "test"

    def _rede_get_access_token(self, force=False):
        """Return the OAuth access token, asking for a new one when it is old.

        The token is kept in memory by each worker: it lasts 24 minutes and costs
        nothing to ask for again.
        """
        self.ensure_one()
        key = (self.env.cr.dbname, self.id, self.sudo().rede_pv)
        now = time.monotonic()
        with _TOKEN_LOCK:
            cached = _TOKEN_CACHE.get(key)
            if cached and not force and cached[1] > now:
                return cached[0]
        provider = self.sudo()
        credentials = f"{provider.rede_pv}:{provider.rede_integration_key}"
        headers = {
            "Authorization": "Basic " + base64.b64encode(credentials.encode()).decode(),
            "Content-Type": "application/x-www-form-urlencoded",
        }
        url = const.TOKEN_URLS[self._rede_environment()]
        try:
            response = requests.post(
                url,
                data={"grant_type": "client_credentials"},
                headers=headers,
                timeout=const.TIMEOUT,
            )
            content = response.json() if response.content else {}
        except (requests.exceptions.RequestException, ValueError) as error:
            _logger.warning("Rede token request failed: %s", error)
            raise ValidationError(
                _("Rede: Could not reach the authentication service.")
            ) from error
        token = content.get("access_token") if response.ok else None
        if not token:
            _logger.warning(
                "Rede refused the credentials (HTTP %s)", response.status_code
            )
            raise ValidationError(
                _("Rede: The credentials (PV and integration key) were refused.")
            )
        lifetime = min(int(content.get("expires_in") or 0) or 1440, 1440)
        age = min(const.TOKEN_MAX_AGE, max(lifetime - 60, 1))
        with _TOKEN_LOCK:
            _TOKEN_CACHE[key] = (token, now + age)
        return token

    def _rede_make_request(self, endpoint, payload=None, method="POST", params=None):
        """Make a request to the e.Rede API and return the JSON answer.

        Rede answers business errors with an HTTP error status and a body carrying
        `returnCode` and `returnMessage`: the body is returned, and the caller
        decides what the code means. A failure with no usable body raises.

        :param str endpoint: The path after the version, e.g. `transactions`.
        :param dict payload: The JSON body.
        :param str method: The HTTP method.
        :param dict params: The query string.
        :return: The decoded answer.
        :rtype: dict
        :raise ValidationError: When Rede cannot be reached or answers without a body.
        """
        self.ensure_one()
        url = (
            f"{const.API_URLS[self._rede_environment()]}/{const.API_VERSION}/{endpoint}"
        )
        _logger.info(
            "Rede request %s %s:\n%s",
            method,
            url,
            pprint.pformat(rede_redact({"params": params, "payload": payload})),
        )
        response = None
        for attempt in range(2):
            headers = {
                "Authorization": f"Bearer {self._rede_get_access_token(force=attempt)}",
                "Accept": "application/json",
            }
            try:
                response = requests.request(
                    method,
                    url,
                    json=payload,
                    params=params,
                    headers=headers,
                    timeout=const.TIMEOUT,
                )
            except requests.exceptions.RequestException as error:
                _logger.warning("Rede request %s %s failed: %s", method, url, error)
                raise ValidationError(
                    _("Rede: Could not reach the payment service.")
                ) from error
            if response.status_code != 401:  # An expired token: ask for a new one.
                break
        try:
            content = response.json() if response.content else {}
        except ValueError:
            content = {}
        _logger.info(
            "Rede answer (HTTP %s):\n%s",
            response.status_code,
            pprint.pformat(rede_redact(content)),
        )
        if not isinstance(content, dict) or (
            not response.ok and not content.get("returnCode")
        ):
            raise ValidationError(
                _(
                    "Rede: The communication with the API failed (HTTP %(status)s).",
                    status=response.status_code,
                )
            )
        return content
