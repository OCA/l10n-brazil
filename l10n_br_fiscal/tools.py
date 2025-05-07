# Copyright (C) 2020  Renato Lima - Akretion <renato.lima@akretion.com.br>
# Copyright (C) 2014  KMEE - www.kmee.com.br
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import csv
import logging
import os
import re
from functools import cache
from unicodedata import normalize
from xml.etree import ElementTree

from erpbrasil.base.misc import punctuation_rm

from odoo import SUPERUSER_ID, api, tools
from odoo.modules.module import get_manifest, get_module_path

from .constants.fiscal import EVENT_ENV_HML, EVENT_ENV_PROD

_logger = logging.getLogger(__name__)


@cache
def declared_xml_ids(module):
    """xml_ids the data and demo files of ``module`` declare.

    Odoo keeps no record of the data file an xml_id comes from, while the end of
    a module update deletes the records whose xml_id was not reloaded by a data
    file (when that xml_id is not in noupdate mode). Reading the declared files
    is therefore the only way to tell a record the module ships from a record
    entered by hand, before handing the latter to the update.
    """
    manifest = get_manifest(module) or {}
    module_path = get_module_path(module)
    names = set()
    for data_file in manifest.get("data", []) + manifest.get("demo", []):
        path = os.path.join(module_path, data_file)
        try:
            if data_file.endswith(".csv"):
                with open(path, newline="", encoding="utf-8") as stream:
                    reader = csv.reader(stream)
                    header = next(reader, None)
                    if not header or "id" not in header:
                        continue
                    index = header.index("id")
                    names.update(
                        row[index].strip()
                        for row in reader
                        if len(row) > index and row[index].strip()
                    )
            elif data_file.endswith(".xml"):
                names.update(
                    element.get("id")
                    for element in ElementTree.parse(path).iter()
                    if element.get("id")
                )
        except Exception:  # noqa: BLE001 - a file we cannot read declares nothing
            _logger.warning("could not read the xml_ids declared by %s", path)
    return frozenset(names)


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
