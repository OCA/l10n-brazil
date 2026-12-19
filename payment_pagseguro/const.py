# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

PAGSEGURO = "pagseguro"

# Hosts of the PagBank API, by the state of the provider ("test" is the sandbox).
# See https://developer.pagbank.com.br/reference/introducao
API_URLS = {
    "test": "https://sandbox.api.pagseguro.com",
    "enabled": "https://api.pagseguro.com",
}
# Host of the session of the 3D Secure SDK. Only the sandbox host is in the
# documentation: the production one follows the same pattern.
SDK_API_URLS = {
    "test": "https://sandbox.sdk.pagseguro.com",
    "enabled": "https://sdk.pagseguro.com",
}
# Value of the `env` parameter of `PagSeguro.setUp`.
SDK_ENVS = {"test": "SANDBOX", "enabled": "PROD"}

SUPPORTED_CURRENCIES = ["BRL"]

# Status of a charge at PagBank, by the transaction state it leads to.
# See https://developer.pagbank.com.br/reference/objeto-charge
PAYMENT_STATUS_MAPPING = {
    "pending": ("WAITING", "IN_ANALYSIS"),
    "authorized": ("AUTHORIZED",),
    "done": ("PAID", "AVAILABLE"),
    "cancel": ("CANCELED",),
    "error": ("DECLINED",),
}

SOFT_DESCRIPTOR_MAX_LENGTH = 17

# Payment method codes of the module, by what the payer uses.
CARD_BRANDS = ("visa", "mastercard", "amex", "diners", "elo", "hipercard")
DEFAULT_PAYMENT_METHOD_CODES = {"card", "pix", "boleto", *CARD_BRANDS}
# Brand names PagBank answers that differ from the codes of `payment.method`.
BRAND_ALIASES = {
    "hiper": "hipercard",
    "americanexpress": "amex",
    "american_express": "amex",
    "dinersclub": "diners",
    "diners_club": "diners",
}

THREEDS_MODES = [
    ("disabled", "Disabled"),
    ("optional", "When the issuer supports it"),
    ("required", "Required"),
]
