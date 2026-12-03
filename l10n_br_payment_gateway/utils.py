# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re

# Keys whose value never goes to a log: card data, documents and contact data.
DROPPED_KEYS = {
    "cvv",
    "ccv",
    "cvc",
    "securitycode",
    "security_code",
    "cardholder",
    "cardholder_name",
    "holder",
    "holdername",
    "holder_name",
    "expirationdate",
    "expiration_date",
    "exp_month",
    "exp_year",
    "expiration_month",
    "expiration_year",
    "expirationmonth",
    "expirationyear",
    "encrypted",
    "encrypted_card",
    "email",
    "identity",
    "document",
    "document_number",
    "tax_id",
    "cpf",
    "cnpj",
    "cpfcnpj",
    "phone",
    "phones",
    "phone_number",
    "address",
    "billing_address",
    "mobilephone",
    "mobile_phone",
    "postalcode",
    "postal_code",
    "zip_code",
    "birthdate",
    "birth_date",
}
# Keys kept with the last four digits only.
MASKED_KEYS = {
    "cardnumber",
    "card_number",
    "number",
    "token",
    "cardtoken",
    "card_token",
    "creditcardnumber",
    "creditcardtoken",
    "number_token",
}


# Card brand by the first digits of the number, in the order of the check (the same
# patterns as detectBrand() of static/src/js/card_form.esm.js).
BRAND_PATTERNS = [
    (
        "elo",
        re.compile(
            r"^(4011|4312|4389|4514|4576|5041|5066|5067|509|6277|6362|6363|650|6516"
            r"|6550)"
        ),
    ),
    ("hipercard", re.compile(r"^(606282|3841)")),
    ("amex", re.compile(r"^3[47]")),
    ("diners", re.compile(r"^3(0[0-5]|[68])")),
    ("visa", re.compile(r"^4")),
    ("mastercard", re.compile(r"^(5[1-5]|2[2-7])")),
]


def detect_brand(number):
    """Code of the card brand (``payment.method``) by the BIN or the card number, for
    the gateways that do not name the brand in their answer; empty when unknown."""
    value = digits(str(number or ""))
    if not value:
        return ""
    return next((code for code, pattern in BRAND_PATTERNS if pattern.match(value)), "")


def digits(value):
    """Keep the digits of a document, phone or zip code."""
    return re.sub(r"\D", "", value or "")


def redact(data):
    """Return a copy of `data` safe for the log: card, documents and contact
    data dropped or masked, at any depth."""
    if isinstance(data, dict):
        result = {}
        for key, value in data.items():
            name = str(key).lower()
            if name in DROPPED_KEYS:
                result[key] = "***"
            elif name in MASKED_KEYS and isinstance(value, str | int):
                text = str(value)
                result[key] = f"***{text[-4:]}" if len(text) > 4 else "***"
            else:
                result[key] = redact(value)
        return result
    if isinstance(data, list | tuple):
        return [redact(value) for value in data]
    return data
