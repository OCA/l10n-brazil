# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.exceptions import ValidationError

from odoo.addons.l10n_br_payment_gateway.utils import redact

# Keys of the Getnet payloads that the common `redact` does not know.
EXTRA_DROPPED_KEYS = {
    "cardholder_name",
    "expiration_month",
    "expiration_year",
    "security_code",
    "document_number",
    "phone_number",
    "first_name",
    "last_name",
    "name",
    "customer",
    "number_token",
    "card_number",
    "qr_code",
}


class GetnetApiError(ValidationError):
    """The gateway refused a request or could not be reached."""

    def __init__(self, message, status_code=None, payload=None):
        super().__init__(message)
        self.status_code = status_code
        self.payload = payload or {}


def _drop_extra(data):
    if isinstance(data, dict):
        return {
            key: "***" if str(key).lower() in EXTRA_DROPPED_KEYS else _drop_extra(value)
            for key, value in data.items()
        }
    if isinstance(data, list | tuple):
        return [_drop_extra(value) for value in data]
    return data


def redact_getnet(data):
    """Payload or answer of Getnet safe for the log: card, documents, contact
    data, the card token and the Pix code are dropped, at any depth."""
    return redact(_drop_extra(data))


def error_message(body):
    """The reason of a Getnet error answer, for the payer and the log."""
    body = body if isinstance(body, dict) else {}
    details = body.get("details") or []
    reasons = [
        detail.get("description_detail") or detail.get("description")
        for detail in details
        if isinstance(detail, dict)
    ]
    reasons = [reason for reason in reasons if reason]
    return "; ".join(reasons) or body.get("message") or ""
