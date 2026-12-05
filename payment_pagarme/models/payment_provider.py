# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import pprint

import requests

from odoo import _, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.l10n_br_payment_gateway.utils import redact

from .. import const

_logger = logging.getLogger(__name__)


class PaymentProvider(models.Model):
    _inherit = "payment.provider"

    code = fields.Selection(
        selection_add=[("pagarme", "Pagar.me")], ondelete={"pagarme": "set default"}
    )
    pagarme_public_key = fields.Char(
        string="Pagar.me Public Key",
        help="The key pk_... of the Pagar.me dashboard. The browser uses it to "
        "tokenize the card; nothing else.",
        required_if_provider="pagarme",
    )
    pagarme_secret_key = fields.Char(
        string="Pagar.me Secret Key",
        help="The key sk_... of the Pagar.me dashboard, of the same mode (test or "
        "live) as the public key.",
        required_if_provider="pagarme",
        groups="base.group_system",
    )
    pagarme_3ds = fields.Selection(
        selection=[
            ("off", "Off"),
            ("on", "Authenticate when possible"),
            ("required", "Required (liability shift only)"),
        ],
        string="Pagar.me 3D Secure",
        default="off",
        required=True,
        help="Off: the card is charged without authentication.\n"
        "Authenticate when possible: the payer goes through 3DS 2.x; a card or an "
        "issuer that cannot authenticate is charged without it.\n"
        "Required: only an authenticated transaction (status Y) is charged.",
    )
    pagarme_pix_expiration = fields.Integer(
        string="Pagar.me Pix Expiration (seconds)",
        default=86400,
        help="How long a Pix charge of the checkout stays payable.",
    )
    pagarme_boleto_days = fields.Integer(
        string="Pagar.me Boleto Due Days",
        default=3,
        help="Days from today to the due date of a boleto issued at the checkout.",
    )
    pagarme_invoice_charge = fields.Selection(
        selection=[("boleto", "Boleto"), ("pix", "Pix")],
        string="Pagar.me Charge on Invoices",
        default="boleto",
        required=True,
        help="What is issued for each open installment of an invoice posted with a "
        "payment mode that generates boletos.",
    )
    pagarme_statement_descriptor = fields.Char(
        string="Pagar.me Statement Descriptor",
        size=22,
        help="Text on the card statement (13 characters for PSP accounts, 22 for "
        "gateway accounts).",
    )

    def _compute_feature_support_fields(self):
        """Override of `payment` to enable additional features."""
        res = super()._compute_feature_support_fields()
        self.filtered(lambda p: p.code == "pagarme").update(
            {
                "support_manual_capture": "full_only",
                "support_refund": "partial",
                "support_installments": True,
            }
        )
        return res

    def _get_supported_currencies(self):
        supported_currencies = super()._get_supported_currencies()
        if self.code == "pagarme":
            supported_currencies = supported_currencies.filtered(
                lambda c: c.name == "BRL"
            )
        return supported_currencies

    def _get_default_payment_method_codes(self):
        default_codes = super()._get_default_payment_method_codes()
        if self.code != "pagarme":
            return default_codes
        return const.DEFAULT_PAYMENT_METHOD_CODES

    def _pagarme_get_environment(self):
        """`live` for an enabled provider, `test` otherwise (3DS hosts differ)."""
        self.ensure_one()
        return "live" if self.state == "enabled" else "test"

    def _pagarme_get_inline_form_values(self):
        """What the script of the inline form needs: no secret."""
        self.ensure_one()
        environment = self._pagarme_get_environment()
        return {
            "public_key": self.pagarme_public_key,
            "api_url": const.API_URL,
            "tds_mode": self.pagarme_3ds,
            "tds_library_url": const.TDS_LIBRARY_URL[environment],
        }

    def _pagarme_make_request(self, endpoint, payload=None, method="POST"):
        """Make a request to the Pagar.me API v5 and return its JSON.

        :raise ValidationError: If the API answers an error or does not answer.
        """
        self.ensure_one()
        url = f"{const.API_URL}/{endpoint.lstrip('/')}"
        _logger.info(
            "Pagar.me %s %s\n%s", method, endpoint, pprint.pformat(redact(payload))
        )
        try:
            response = requests.request(
                method,
                url,
                json=payload,
                auth=(self.sudo().pagarme_secret_key or "", ""),
                timeout=30,
            )
        except (requests.exceptions.ConnectionError, requests.exceptions.Timeout):
            _logger.exception("Unable to reach Pagar.me at %s", url)
            raise ValidationError(
                _("Pagar.me: Could not establish the connection to the API.")
            ) from None
        try:
            data = response.json() if response.content else {}
        except ValueError:
            data = {}
        if not response.ok:
            _logger.warning(
                "Pagar.me answered %s at %s:\n%s",
                response.status_code,
                endpoint,
                pprint.pformat(redact(data)),
            )
            raise ValidationError(
                _(
                    "Pagar.me: The communication with the API failed "
                    "(HTTP %(status)s): %(message)s",
                    status=response.status_code,
                    message=self._pagarme_get_error_message(data),
                )
            )
        return data

    @staticmethod
    def _pagarme_get_error_message(data):
        """The reason of an error answer: `message` and the list of `errors`."""
        if not isinstance(data, dict):
            return ""
        message = data.get("message") or ""
        errors = data.get("errors") or {}
        details = []
        if isinstance(errors, dict):
            for field, reasons in errors.items():
                details.append(f"{field}: {'; '.join(map(str, reasons))}")
        return "; ".join(filter(None, [message, *details]))

    def _pagarme_fetch_pdf(self, url):
        """The PDF of a boleto, or None: it is a convenience, never an error."""
        self.ensure_one()
        try:
            response = requests.get(
                url, auth=(self.sudo().pagarme_secret_key or "", ""), timeout=30
            )
        except requests.exceptions.RequestException:
            return None
        content_type = response.headers.get("Content-Type", "")
        if response.ok and "pdf" in content_type.lower():
            return response.content
        return None
