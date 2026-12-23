# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re
import unicodedata

from odoo.addons.l10n_br_payment_gateway.utils import redact

# Cielo specific keys, on top of the ones the common `redact` already drops
# (card data, documents, e-mail, address): the 3DS proof, the credentials and
# the Pix QR code, which have no place in a log.
EXTRA_DROPPED_KEYS = frozenset(
    {
        "cavv",
        "xid",
        "accesstoken",
        "access_token",
        "merchantkey",
        "clientsecret",
        "client_secret",
        "qrcodestring",
        "qrcodebase64image",
        "cardonfile",
        "identitytype",
        "billing",
    }
)


def _drop_extra(data):
    if isinstance(data, dict):
        return {
            key: (
                "***" if str(key).lower() in EXTRA_DROPPED_KEYS else _drop_extra(value)
            )
            for key, value in data.items()
        }
    if isinstance(data, list | tuple):
        return [_drop_extra(value) for value in data]
    return data


def redact_payload(data):
    """Return a copy of a Cielo request or response that is safe for the log.

    The card number keeps its last four digits only; the security code, the
    holder, the expiration date, the documents, the contact data and the 3DS
    proof are dropped, at any depth.
    """
    return redact(_drop_extra(data))


def only_letters(name, upper=False):
    """Return a name as Cielo takes it in boletos: without accents or symbols.

    Cielo only accepts letters, spaces, hyphen and apostrophe in the name of
    the payer of a boleto.
    """
    text = unicodedata.normalize("NFKD", name or "")
    text = text.encode("ascii", "ignore").decode()
    text = re.sub(r"[^A-Za-z\-' ]", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text.upper() if upper else text


def alphanumeric(value):
    """Keep only the characters Cielo accepts in a `MerchantOrderId`."""
    return re.sub(r"[^A-Za-z0-9]", "", value or "")


def digitable_line_from_barcode(barcode):
    """Return the digitable line (47 digits) of a bank boleto barcode (44).

    Banco do Brasil boletos come from Cielo without the digitable line, which
    the payer needs to see to pay on the bank app.
    """
    digits = re.sub(r"\D", "", barcode or "")
    if len(digits) != 44:
        return ""

    def mod10(block):
        total = 0
        for index, char in enumerate(reversed(block)):
            product = int(char) * (2 if index % 2 == 0 else 1)
            total += product // 10 + product % 10
        return str((10 - total % 10) % 10)

    fields = (
        digits[0:4] + digits[19:24],
        digits[24:34],
        digits[34:44],
    )
    line = "".join(field + mod10(field) for field in fields)
    return line + digits[4] + digits[5:19]
