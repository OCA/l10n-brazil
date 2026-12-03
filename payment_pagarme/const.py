# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

# One URL for test and live: the keys of the account tell them apart.
API_URL = "https://api.pagar.me/core/v5"

# Stone 3DS 2.x: the library the browser loads and the host that issues its token.
TDS_LIBRARY_URL = {
    "test": "https://3ds-nx-js.stone.com.br/test/v2/3ds2.min.js",
    "live": "https://3ds-nx-js.stone.com.br/live/v2/3ds2.min.js",
}
TDS_API_URL = {
    "test": "https://3ds-sdx.stone.com.br/v2",
    "live": "https://3ds.stone.com.br/v2",
}

DEFAULT_PAYMENT_METHOD_CODES = {
    "card",
    "visa",
    "mastercard",
    "elo",
    "amex",
    "hipercard",
    "pix",
    "boleto",
}

# `payment_method` of the Pagar.me payment, by code of the Odoo payment method.
PAYMENT_METHODS = {"pix": "pix", "boleto": "boleto"}

# Brand of the card (`card.brand` of the transaction) to code of the payment method.
BRAND_CODES = {
    "visa": "visa",
    "mastercard": "mastercard",
    "elo": "elo",
    "amex": "amex",
    "hipercard": "hipercard",
    "diners": "diners",
}

# Status of the charge, by Odoo transaction state.
STATUS_MAPPING = {
    "pending": ("pending", "processing", "underpaid"),
    "done": ("paid", "overpaid"),
    "canceled": ("canceled",),
    "error": ("failed",),
}
# Status of the last transaction of a card charge that is an authorization.
AUTHORIZED_STATUSES = ("authorized_pending_capture", "waiting_capture")

# 3DS `trans_status`: Y authenticated, A attempt, C challenge requested (the issuer
# may answer later), N not authenticated, R denied, U unavailable, I information only.
TDS_LIABILITY_SHIFT = ("Y",)
TDS_AUTHENTICATED = ("Y", "A", "C")
TDS_REFUSED = ("N", "R")

# Webhook events that carry an order or a charge worth looking up.
WEBHOOK_EVENTS = (
    "order.paid",
    "order.payment_failed",
    "order.canceled",
    "charge.paid",
    "charge.payment_failed",
    "charge.refunded",
    "charge.partial_canceled",
    "charge.pending",
    "charge.processing",
    "charge.underpaid",
    "charge.overpaid",
    "charge.chargedback",
    "chargeback.received",
)
