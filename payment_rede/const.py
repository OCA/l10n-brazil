# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

# Base URLs of the e.Rede API by provider state (the version goes after them).
API_URLS = {
    "enabled": "https://api.userede.com.br/erede",
    "test": "https://sandbox-erede.useredecloud.com.br",
}
API_VERSION = "v2"
# OAuth 2.0 token endpoints (client credentials: PV as client id, integration key as
# client secret).
TOKEN_URLS = {
    "enabled": "https://api.userede.com.br/redelabs/oauth2/token",
    "test": "https://rl7-sandbox-api.useredecloud.com.br/oauth2/token",
}
# The token lasts 24 minutes; Rede recommends renewing between 15 and 23.
TOKEN_MAX_AGE = 15 * 60

TIMEOUT = 30

SUPPORTED_CURRENCIES = ["BRL"]

DEFAULT_PAYMENT_METHOD_CODES = {
    "card",
    "visa",
    "mastercard",
    "elo",
    "amex",
    "diners",
    "hipercard",
    "pix",
}

MAX_INSTALLMENTS = 12
MAX_SOFT_DESCRIPTOR_SIZE = 18

# Return codes of the authorization and the query.
CODE_SUCCESS = "00"
CODE_3DS_REDIRECT = "220"
CODE_NOT_FOUND = "78"
CODE_PIX_EXPIRED = "3036"
# Return codes of the cancellation.
CODE_REFUND_DONE = "359"
CODE_REFUND_REQUESTED = "360"
REFUND_CODES = (CODE_REFUND_DONE, CODE_REFUND_REQUESTED)

# `authorization.status` of the query.
STATUS_APPROVED = "approved"
STATUS_PENDING = "pending"
STATUS_DENIED = "denied"
STATUS_CANCELED = "canceled"
# `refunds.status` of the query.
REFUND_STATUS_DONE = "done"
REFUND_STATUS_DENIED = "denied"

# 3DS: how the provider setting maps to `threeDSecure.onFailure`.
THREE_D_SECURE_ON_FAILURE = {"optional": "continue", "required": "decline"}

# Brand name returned by Rede (normalized: lower case, letters and digits only) to the
# code of the payment method.
BRAND_CODES = {
    "visa": "visa",
    "mastercard": "mastercard",
    "elo": "elo",
    "americanexpress": "amex",
    "amex": "amex",
    "diners": "diners",
    "dinersclub": "diners",
    "hipercard": "hipercard",
    "hiper": "hipercard",
    "cabal": "cabal",
}

WEBHOOK_EVENT_PIX = "PV.UPDATE_TRANSACTION_PIX"
WEBHOOK_EVENT_PIX_REFUND = "PV.REFUND_PIX"

# A card payment that waits for the 3DS result and has no answer after this many
# minutes is canceled by the cron.
PENDING_3DS_TIMEOUT_MINUTES = 60
# The cron looks at transactions of the last days.
CRON_LOOKBACK_DAYS = 15
