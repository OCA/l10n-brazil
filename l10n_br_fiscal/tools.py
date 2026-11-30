# Copyright (C) 2020  Renato Lima - Akretion <renato.lima@akretion.com.br>
# Copyright (C) 2014  KMEE - www.kmee.com.br
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import logging
import os
import re
from datetime import datetime
from unicodedata import normalize

import pytz
from erpbrasil.base.misc import punctuation_rm

from odoo import SUPERUSER_ID, api, fields, tools

from .constants.fiscal import EVENT_ENV_HML, EVENT_ENV_PROD

_logger = logging.getLogger(__name__)


def fiscal_reference_date(company, reference_date=None):
    """Return the calendar date, in the company's timezone, of
    ``reference_date`` (a naive UTC datetime as stored by Odoo, or a date;
    defaults to now).

    Validity windows stored as dates are civil dates: comparing them with a
    UTC datetime would move a document issued late in the evening in Brazil
    to the next day.
    """
    if not reference_date:
        reference_date = fields.Datetime.now()
    if not isinstance(reference_date, datetime):
        return reference_date
    tz_name = (company and company.partner_id.tz) or "America/Sao_Paulo"
    utc_dt = reference_date
    if utc_dt.tzinfo is None:
        utc_dt = pytz.utc.localize(utc_dt)
    return utc_dt.astimezone(pytz.timezone(tz_name)).date()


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
    Set Journal in Fiscal Operation by 'ir.property'
    :param company: Company Object
    :param values: Dict with Journal and Fiscal Operation
    """
    _logger.info(
        f"Create or Inform Journal in Fiscal Operation for {company.name} Property ..."
    )
    env = api.Environment(cr, SUPERUSER_ID, {})
    for value in values:
        fiscal_operation = value.get("fiscal_operation")
        journal = value.get("journal")
        data_op_fiscal = "l10n_br_fiscal.operation," + str(env.ref(fiscal_operation).id)
        property_fiscal_op = env["ir.property"].search(
            [
                ("res_id", "=", data_op_fiscal),
                ("company_id", "=", company.id),
            ]
        )

        data_journal = "account.journal," + str(env.ref(journal).id)
        if property_fiscal_op:
            property_fiscal_op.value_reference = data_journal
        else:
            env["ir.property"].create(
                {
                    "name": f"{fiscal_operation}_{journal}",
                    "fields_id": env["ir.model.fields"]
                    .search(
                        [
                            ("model", "=", "l10n_br_fiscal.operation"),
                            ("name", "=", "journal_id"),
                        ]
                    )
                    .id,
                    "value": data_journal,
                    "res_id": data_op_fiscal,
                    "company_id": company.id,
                }
            )
