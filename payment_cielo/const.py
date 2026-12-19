# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

# Endpoints of the Cielo E-commerce API 3.0.
# See https://docs.cielo.com.br/ecommerce-cielo
API_URLS = {
    "test": {
        "transaction": "https://apisandbox.cieloecommerce.cielo.com.br",
        "query": "https://apiquerysandbox.cieloecommerce.cielo.com.br",
    },
    "prod": {
        "transaction": "https://api.cieloecommerce.cielo.com.br",
        "query": "https://apiquery.cieloecommerce.cielo.com.br",
    },
}

# 3DS 2.x authentication (MPI v2.1): access token API and browser script.
# See https://docs.cielo.com.br/ecommerce-cielo/docs/2-criar-o-token-de-acesso
MPI_URLS = {
    "test": {
        "token": "https://mpisandbox.braspag.com.br/v2/auth/token",
        "script": "https://mpisandbox.braspag.com.br/Scripts/BP.Mpi.3ds21.min.js",
        "environment": "SDB",
    },
    "prod": {
        "token": "https://mpi.braspag.com.br/v2/auth/token",
        "script": "https://mpi.braspag.com.br/Scripts/BP.Mpi.3ds21.min.js",
        "environment": "PRD",
    },
}

SUPPORTED_CURRENCIES = ["BRL"]

# Status of a payment on the Cielo side.
# See https://docs.cielo.com.br/ecommerce-cielo/reference/payment-status
STATUS_NOT_FINISHED = 0
STATUS_AUTHORIZED = 1
STATUS_CONFIRMED = 2
STATUS_DENIED = 3
STATUS_VOIDED = 10
STATUS_REFUNDED = 11
STATUS_PENDING = 12
STATUS_ABORTED = 13
STATUS_SCHEDULED = 20

# Card payments.
PAYMENT_STATUS_MAPPING = {
    "pending": (STATUS_NOT_FINISHED, STATUS_PENDING, STATUS_SCHEDULED),
    "authorized": (STATUS_AUTHORIZED,),
    "done": (STATUS_CONFIRMED,),
    "cancel": (STATUS_VOIDED, STATUS_REFUNDED),
    "error": (STATUS_DENIED, STATUS_ABORTED),
}

# Pix and boleto: status 0 means that the charge could not be generated, and 1
# that the boleto was generated and can be paid.
CHARGE_STATUS_MAPPING = {
    "pending": (STATUS_AUTHORIZED, STATUS_PENDING),
    "done": (STATUS_CONFIRMED,),
    "cancel": (STATUS_VOIDED, STATUS_REFUNDED),
    "error": (STATUS_NOT_FINISHED, STATUS_DENIED, STATUS_ABORTED),
}

# Return codes of a successful void, in the answer of the void request.
VOID_SUCCESS_CODES = ("0", "9")

# `ChangeType` of the notification that reports a status change of a payment.
NOTIFICATION_STATUS_CHANGE = 1

# Brand named by Cielo -> code of the payment method.
BRAND_PAYMENT_METHOD_CODES = {
    "Visa": "visa",
    "Master": "mastercard",
    "Amex": "amex",
    "Elo": "elo",
    "Hipercard": "hipercard",
    "Diners": "diners",
    "Discover": "discover",
    "JCB": "jcb",
}

# Brands that Cielo only accepts in a single installment.
SINGLE_INSTALLMENT_BRANDS = ("Diners", "Discover", "JCB")

# The codes of the payment methods to activate when the provider is activated.
DEFAULT_PAYMENT_METHOD_CODES = {
    "card",
    "visa",
    "mastercard",
    "amex",
    "elo",
    "hipercard",
    "diners",
    "discover",
    "jcb",
    "pix",
    "boleto",
}

# Card brands accepted by Cielo, keyed by the value sent in the `Brand` field.
# The values are the prefixes (BINs) used to detect the brand from the card
# number, in the order they must be evaluated: the specific ones (Elo,
# Hipercard) are not to be shadowed by the generic Visa and Master prefixes.
CARD_BRANDS = {
    "Elo": (
        "401178",
        "401179",
        "431274",
        "438935",
        "451416",
        "457393",
        "457631",
        "457632",
        "504175",
        "506699",
        "509",
        "627780",
        "636297",
        "636368",
        "650",
        "6516",
        "6550",
    ),
    "Hipercard": ("606282", "3841"),
    "Amex": ("34", "37"),
    "Diners": ("301", "305", "36", "38"),
    "Discover": ("6011", "622", "64", "65"),
    "JCB": ("35",),
    "Aura": ("50",),
    "Visa": ("4",),
    "Master": ("2", "5"),
}

SOFT_DESCRIPTOR_MAX_LENGTH = 13
# 25 characters is the tightest limit of the Pix and boleto requests.
MERCHANT_ORDER_ID_MAX_LENGTH = 25
# The longest a Cielo2 Pix QR code lives, in seconds.
PIX_MAX_EXPIRATION = 86400

# Keys of the 3DS result that are forwarded to the authorization.
EXTERNAL_AUTHENTICATION_KEYS = ("Cavv", "Xid", "Eci", "Version", "ReferenceId")


def get_card_brand(card_number):
    """Return the Cielo brand matching the card number, or ``None``."""
    digits = "".join(char for char in (card_number or "") if char.isdigit())
    for brand, prefixes in CARD_BRANDS.items():
        if digits.startswith(prefixes):
            return brand
    return None
