# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

# Sources of every field below (checked in 2026-11, no sandbox call was made):
# - Getnet-Brasil/payment-magento (official Getnet module): endpoints, hosts,
#   OAuth path, Pix and boleto answers, webhook payload and statuses.
# - ramon/getnet-py and rjsandim/GetnetSDK (public SDKs): /v1 credit, token,
#   boleto, cancel and confirm, with the recorded answers of the sandbox
#   (cassettes of ramon/getnet-py) for credit, installments, denial, boleto.
# - Getnet "3DS Getnet - Manual de Integracao v1.6": the 3DS fields.

API_URLS = {
    "test": "https://api-homologacao.getnet.com.br",
    "enabled": "https://api.getnet.com.br",
}
TIMEOUT = 60

AUTH_PATH = "/auth/oauth/v2/token"
TOKEN_PATH = "/v1/tokens/card"
CREDIT_PATH = "/v1/payments/credit"
CREDIT_CONFIRM_PATH = "/v1/payments/credit/{}/confirm"
CREDIT_CANCEL_PATH = "/v1/payments/credit/{}/cancel"
BOLETO_PATH = "/v1/payments/boleto"
PIX_PATH = "/v1/payments/qrcode/pix"
# Not validated in the sandbox: the consultation of a payment by its id.
PAYMENT_PATH = "/v1/payments/{}"

# transaction_type of /v1/payments/credit.
TYPE_FULL = "FULL"
TYPE_NO_INTEREST = "INSTALL_NO_INTEREST"
TYPE_WITH_INTEREST = "INSTALL_WITH_INTEREST"

# Getnet statuses (readme of rjsandim/GetnetSDK and the webhook of the official
# module) mapped to the state of the transaction.
PENDING_STATUSES = ("PENDING", "WAITING", "REGISTERED")
AUTHORIZED_STATUSES = ("AUTHORIZED",)
DONE_STATUSES = ("APPROVED", "CONFIRMED", "PAID", "CAPTURED")
CANCEL_STATUSES = ("CANCELED", "CANCELLED", "EXPIRED")
ERROR_STATUSES = ("DENIED", "ERROR", "NOT APPROVED", "REJECTED")

# The codes of the payment methods to activate when Getnet is activated.
DEFAULT_PAYMENT_METHOD_CODES = {
    "card",
    "visa",
    "mastercard",
    "amex",
    "elo",
    "hipercard",
    "diners",
    "pix",
    "boleto",
}

# Brand names of Getnet (lower case, no spaces) to codes of payment methods.
BRAND_CODES = {
    "visa": "visa",
    "mastercard": "mastercard",
    "master": "mastercard",
    "amex": "amex",
    "americanexpress": "amex",
    "elo": "elo",
    "hipercard": "hipercard",
    "diners": "diners",
    "dinersclub": "diners",
}

# ECI values that tell the 3DS authentication succeeded (3DS Getnet manual).
AUTHENTICATED_ECI = ("01", "02", "05", "06")
