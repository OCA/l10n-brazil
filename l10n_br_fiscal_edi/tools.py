# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re
import unicodedata
from dataclasses import dataclass
from datetime import date, datetime, timezone

from psycopg2 import OperationalError
from psycopg2.errorcodes import SERIALIZATION_FAILURE

from odoo import fields


def tax_authority_date_to_utc(value):
    """Convert a date of the tax authority answer into a UTC naive string.

    The answer carries the local time with an offset (for example
    2026-10-02T10:15:00-03:00, or -04:00 in MT/AM), but the Datetime fields keep
    naive UTC. A value without offset is kept as it is.
    """
    if not value:
        return False
    if not isinstance(value, datetime):
        if hasattr(value, "to_datetime"):  # xsdata XmlDateTime
            value = value.to_datetime()
        else:
            value = datetime.fromisoformat(value)
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc).replace(tzinfo=None)
    return fields.Datetime.to_string(value)


# Limits of xCorrecao in the e110110 schema.
CORRECTION_MIN_LENGTH = 15
CORRECTION_MAX_LENGTH = 1000

# Typographic characters mapped to the closest keyboard equivalent.
_CORRECTION_CHAR_MAP = {
    "\U00002018": "'",
    "\U00002019": "'",
    "\U0000201a": "'",
    "\U0000201b": "'",
    "\U00002032": "'",
    "\U0000201c": '"',
    "\U0000201d": '"',
    "\U0000201e": '"',
    "\U0000201f": '"',
    "\U000000ab": '"',
    "\U000000bb": '"',
    "\U00002033": '"',
    "\U00002010": "-",
    "\U00002011": "-",
    "\U00002012": "-",
    "\U00002013": "-",
    "\U00002014": "-",
    "\U00002015": "-",
    "\U00002212": "-",
    "\U00002022": "-",
    "\U00002026": "...",
    "\U000020ac": "EUR",
    "\U0000200b": "",
    "\U0000200c": "",
    "\U0000200d": "",
    "\U0000feff": "",
    "\U000000ad": "",
}

_WHITESPACE_RE = re.compile(r"\s+")


def _is_blank(char):
    # C0/C1 controls and every kind of space separator
    return unicodedata.category(char) in ("Cc", "Zs", "Zl", "Zp")


def normalize_correction_text(text):
    """Return ``(text, invalid_chars)`` for the e110110 schema (U+0020 to U+00FF).

    Characters it cannot accept are kept in the text and listed, so the caller
    refuses the text instead of silently changing its meaning.
    """
    result = []
    invalid = []
    for char in unicodedata.normalize("NFC", text or ""):
        char = _CORRECTION_CHAR_MAP.get(char, char)
        for item in char:
            if _is_blank(item):
                result.append(" ")
            elif ord(item) <= 0xFF:
                result.append(item)
            else:
                # per character, so Latin-1 signs such as ordinals stay as they are
                folded = unicodedata.normalize("NFKC", item)
                if folded != item and all(0x20 <= ord(c) <= 0xFF for c in folded):
                    result.append(folded)
                else:
                    result.append(item)
                    if item not in invalid:
                        invalid.append(item)
    normalized = _WHITESPACE_RE.sub(" ", "".join(result)).strip()
    return normalized, [c for c in invalid if c in normalized]


# Context key of the import: it never creates a product, a unit, an NCM, a CEST or a
# CFOP that the file mentions and the database does not have.
EDI_IMPORT_NO_CREATE = "edi_import_no_create"
# context key of the import of the demo data, which holds locks on the table
EDI_IMPORT_DEMO = "edi_import_demo"


class EdiImportConcurrencyError(OperationalError):
    """The note was imported by a transaction that committed after this one began.

    The transaction cannot see that document (its snapshot is older), so it cannot
    answer that the note was already imported. Raised as a serialization failure,
    which makes the framework roll back and run the call again in a new transaction,
    where the document exists."""

    pgcode = SERIALIZATION_FAILURE


@dataclass(frozen=True)
class EdiParsedFile:
    """What a reader found in a fiscal file, before anything is created."""

    reader: str  # "nfe" | "cte" | "nfse" | "mdfe"
    document_type_code: str  # "55" | "57" | "SE" | "58"
    access_key: str  # only digits, 44 or 50
    issuer_vat: str  # only digits
    # ((role, digits), ...) in priority order; role in
    # ("recipient", "taker", "issuer")
    company_vats: tuple
    status: str  # "authorized" | "cancelled" | "denied" | "unknown"
    status_code: str  # cStat or ""
    binding: object  # what the reader needs in _edi_import_create
    file_name: str
    content: bytes


@dataclass(frozen=True)
class EdiInstallment:
    number: str  # "001", "002"
    date_due: date
    amount: float  # positive, in the currency of the document


@dataclass(frozen=True)
class EdiPayment:
    means: str  # tPag; "" = unknown; "90" = no payment
    amount: float
    term: str  # "cash" | "installments"  (indPag 0 / 1)
    description: str = ""  # xPag when tPag = "99"
    label: str = ""  # name of the means, for the page of the payments


@dataclass(frozen=True)
class EdiLot:
    name: str
    quantity: float  # in the unit declared by the line
    date_manufacture: date | None
    date_expiry: date | None


@dataclass(frozen=True)
class EdiPartnerData:
    """What the file declares about a partner (issuer, recipient, taker, carrier)."""

    role: str  # "issuer" | "recipient" | "taker" | "carrier"
    vat: str = ""  # only digits; "" when the file carries no CNPJ nor CPF
    name: str = ""  # razao social
    state_tax_number: str = ""  # inscricao estadual
    street: str = ""
    street_number: str = ""
    district: str = ""
    zip_code: str = ""
    city: str = ""
    state_code: str = ""
