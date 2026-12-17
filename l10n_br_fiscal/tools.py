# Copyright (C) 2020  Renato Lima - Akretion <renato.lima@akretion.com.br>
# Copyright (C) 2014  KMEE - www.kmee.com.br
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import logging
import os
import re
from unicodedata import normalize

import pytz
from erpbrasil.base.misc import punctuation_rm

from odoo import SUPERUSER_ID, api, fields, tools

from .constants.fiscal import EVENT_ENV_HML, EVENT_ENV_PROD

_logger = logging.getLogger(__name__)


DEFAULT_COMPANY_TIMEZONE = "America/Sao_Paulo"


def company_timezone(company):
    """Return the time zone (``pytz``) the fiscal facts of ``company`` live in.

    The emission date and the month of the access key of a document are civil
    facts of the company that issues it, so they must be read in its time zone
    and never in the one of whoever is logged in, which differs from user to
    user (and may be empty).

    :param company: res.company (falls back to America/Sao_Paulo when the
        company/partner has no timezone set, or when there is no company).
        A res.partner is also accepted: res.company only carries a timezone
        through its partner_id, while res.partner carries it directly.
    :return: a ``pytz`` timezone.
    """
    partner = getattr(company, "partner_id", company) if company else None
    return pytz.timezone((partner and partner.tz) or DEFAULT_COMPANY_TIMEZONE)


def company_datetime(company, value=None):
    """Return ``value`` as an aware datetime in the time zone of the company.

    :param company: res.company used to resolve the timezone, see
        :func:`company_timezone`.
    :param value: Optional datetime (naive datetimes are assumed to be in
        UTC, as stored by Odoo); defaults to now().
    :return: An aware ``datetime`` in the company's local timezone.
    """
    if not value:
        value = fields.Datetime.now()
    if value.tzinfo is None:
        value = pytz.utc.localize(value)
    return value.astimezone(company_timezone(company))


def domain_field_codes(
    field_codes,
    field_name="code_unmasked",
    delimiter=",",
    operator1="=",
    operator2="=ilike",
    code_size=8,
):
    field_codes = field_codes.replace(" ", "").replace(".", "")
    if delimiter == ",":
        field_codes = field_codes.replace(";", ",")
    list_codes = [c for c in field_codes.split(delimiter) if c]

    domain = []

    if (
        len(list_codes) > 1
        and operator1 not in ("!=", "not ilike")
        and operator2 not in ("!=", "not ilike")
    ):
        domain += ["|"] * (len(list_codes) - 1)

    for n in list_codes:
        if "_" in n:
            code_part, exception_part = n.split("_", 1)
            domain += [
                "&",
                (field_name, operator1, code_part),
                ("exception", operator1, exception_part),
            ]
        elif len(n) == code_size:
            domain.append((field_name, operator1, n))
        elif len(n) < code_size:
            domain.append((field_name, operator2, n + "%"))

    return domain


def date_validity_domain(
    reference_date, date_start_field="date_start", date_end_field="date_end"
):
    """Domain fragment matching records valid on `reference_date`.

    A record is considered valid when it has no start date or the start
    date is not after `reference_date`, and it has no end date or the end
    date is not before `reference_date`.
    """
    return [
        "|",
        (date_start_field, "=", False),
        (date_start_field, "<=", reference_date),
        "|",
        (date_end_field, "=", False),
        (date_end_field, ">=", reference_date),
    ]


def path_edoc_company(company_id):
    db_name = company_id._cr.dbname
    filestore = tools.config.filestore(db_name)
    return "/".join([filestore, "edoc", punctuation_rm(company_id.vat)])


def build_edoc_path(
    company_id, ambiente, tipo_documento, ano, mes, serie=False, numero=False
):
    caminho = path_edoc_company(company_id)

    if ambiente not in (EVENT_ENV_PROD, EVENT_ENV_HML):
        _logger.error("Ambiente não informado, salvando na pasta de Homologação!")

    if ambiente == EVENT_ENV_PROD:
        caminho = os.path.join(caminho, "producao/")
    else:
        caminho = os.path.join(caminho, "homologacao/")

    caminho = os.path.join(caminho, tipo_documento)
    caminho = os.path.join(caminho, str(ano) + "-" + str(mes) + "/")

    if serie and numero:
        caminho = os.path.join(caminho, str(serie) + "-" + str(numero) + "/")
    try:
        os.makedirs(caminho, exist_ok=True)
    except Exception as e:
        _logger.error(f"Falha de permissão ao acessar diretorio do e-doc {e}")
    return caminho


# Control characters (TAB etc.) are rejected by the NF-e XSD text patterns,
# which only accept characters from space (0x20) upward.
_CONTROL_CHARS_RE = re.compile(r" *[\x00-\x1f\x7f][\x00-\x1f\x7f ]*")


def remove_non_ascii_characters(value):
    result = ""
    if value and isinstance(value, str):
        result = (
            normalize("NFKD", value)
            .encode("ASCII", "ignore")
            .decode("ASCII")
            .replace("\n", "")
            .replace("\r", "")
        )
        # Remaining control characters (e.g. TABs pasted from a spreadsheet)
        # become a single space; plain spaces are left untouched.
        result = _CONTROL_CHARS_RE.sub(" ", result).strip()

    return result


def set_journal_in_fiscal_operation(cr, company, values):
    """
    Set Journal in Fiscal Operation by updating the company-dependent journal_id field.
    :param company: Company Object
    :param values: Dict with Journal and Fiscal Operation
    """
    _logger.info(f"Setting Journal in Fiscal Operation for {company.name}...")
    env = api.Environment(cr, SUPERUSER_ID, {})
    for value in values:
        fiscal_operation = value.get("fiscal_operation")
        journal = value.get("journal")
        operation = env.ref(fiscal_operation)
        journal_record = env.ref(journal)
        operation.with_company(company).journal_id = journal_record
