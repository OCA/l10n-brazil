# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re

from odoo.addons.l10n_br_payment_gateway.utils import digits, redact

from . import const

# Keys of the Asaas API that the common filter (`redact`) does not drop.
EXTRA_DROPPED_KEYS = {"name", "addressnumber", "addresscomplement"}


def redact_for_log(data):
    """Return a copy of an Asaas payload or response safe for the log."""
    if isinstance(data, dict):
        return redact(
            {
                key: "***"
                if str(key).lower() in EXTRA_DROPPED_KEYS
                else redact_for_log(value)
                for key, value in data.items()
            }
        )
    if isinstance(data, list | tuple):
        return [redact_for_log(value) for value in data]
    return data


def detect_brand(number):
    """Code of the `payment.method` of the brand of a card number, by its prefix."""
    number = digits(number)
    for brand, pattern in (
        (
            "elo",
            r"^(4011|4312|4389|4514|4576|5041|5066|5067|509|6277|6362|6363"
            r"|650|6516|6550)",
        ),
        ("hipercard", r"^(606282|3841)"),
        ("amex", r"^3[47]"),
        ("diners", r"^3(0[0-5]|[68])"),
        ("visa", r"^4"),
        ("mastercard", r"^(5[1-5]|2[2-7])"),
    ):
        if re.match(pattern, number):
            return brand
    return ""


def max_installments(brand):
    if brand in const.LARGE_INSTALLMENT_BRANDS:
        return const.MAX_INSTALLMENTS_VISA_MASTERCARD
    return const.MAX_INSTALLMENTS
