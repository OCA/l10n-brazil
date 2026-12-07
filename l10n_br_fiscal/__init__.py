# Copyright 2025 - TODAY Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from . import models
from . import wizards
from .hooks import post_init_hook

import csv
from io import StringIO
import logging
import os
from odoo import SUPERUSER_ID, api
from odoo.tools import convert
from .demo import DEMO_NCM, DEMO_NBM, DEMO_NBS, DEMO_CEST

_logger = logging.getLogger(__name__)


def convert_csv_import(
    cr, module, fname, csvcontent, idref=None, mode="init", noupdate=False
):
    """
    This is a monkey patch allowing filtering for faster demo/test loading
    and allowing to force noupdate=True for some key fiscal data.
    """
    filename, _ext = os.path.splitext(os.path.basename(fname))
    model = filename.split("-")[0]
    # is is one of the very large fiscal CSV data files?
    if model in (
        "l10n_br_fiscal.ncm",
        "l10n_br_fiscal.nbm",
        "l10n_br_fiscal.nbs",
        "l10n_br_fiscal.cest",
    ):
        noupdate = True
        # now we will figure out if we are in demo/test mode
        # at this early stage of data module loading, the demo flag of the fiscal module
        # can still be False, that's why we will consider it's the demo/test mode
        # if the demo flag is set for the l10n_br_base module.
        env = api.Environment(cr, SUPERUSER_ID, {})
        modules = env["ir.module.module"].search(
            [("name", "in", ("l10n_br_base", "l10n_br_fiscal"))]
        )
        if any(module.demo for module in modules):
            # Then we will filter and load only the demo records:
            input_stream = StringIO(csvcontent.decode())
            output_stream = StringIO()
            csv_reader = csv.reader(input_stream)
            csv_writer = csv.writer(output_stream)
            header = next(csv_reader)
            csv_writer.writerow(header)

            # Filter and write rows matching the IDs
            id_column_values = globals().get(f"DEMO_{model.split('.')[-1].upper()}")
            line_count = 0
            for row in csv_reader:
                if row[0].replace('"', "") in id_column_values:
                    csv_writer.writerow(row)
                    line_count += 1

            _logger.info(
                f"(faster demo/test mode: loading only {line_count} demo lines)"
            )

            # Get the filtered content as a string
            output_stream.seek(0)
            csvcontent = output_stream.getvalue().encode()

    # The data files of this module declare the xml_ids of the fiscal data
    # following the conventions of the editable-data mixin (tax_<domain>_<rate>,
    # ncm_..., ...). On a migrated database the same records already exist but
    # carry no xml_id (they were created by hand, or by an older data file):
    # the loader would then try to CREATE them again and die on a unique
    # constraint (typically the tax `name`). Attach the xml_ids the file is
    # about to create to the matching existing records first, so the loader
    # updates them instead of inserting duplicates.
    _attach_declared_xml_ids(cr, module, fname, csvcontent, model)

    return convert.convert_csv_import._original_method(
        cr, module, fname, csvcontent, idref, mode, noupdate
    )


def _declared_rows(csvcontent):
    """Return the values of every row a data file declares, keyed by its id."""
    reader = csv.reader(StringIO(csvcontent.decode()))
    header = next(reader)
    id_index = header.index("id") if "id" in header else 0
    rows = {}
    for row in reader:
        if len(row) <= id_index:
            continue
        name = row[id_index].strip().strip('"')
        if name:
            rows[name] = dict(zip(header, row, strict=False))
    return rows


def _missing_xml_ids(env, module, rows):
    """Return the xml_ids declared by the file that the database does not hold."""
    DataModel = env["ir.model.data"].sudo()
    already = set(
        DataModel.search([("module", "=", module), ("name", "in", list(rows))]).mapped(
            "name"
        )
    )
    return set(rows) - already


def _create_xml_id(DataModel, module, model_name, xml_name, res_id):
    DataModel.create(
        {
            "module": module,
            "name": xml_name,
            "model": model_name,
            "res_id": res_id,
            "noupdate": True,
        }
    )


def _attach_by_name(Model, DataModel, module, rows, wanted):
    """Attach the xml_ids whose row ``name`` an existing record already carries.

    An official row whose name is already carried by a record of the database
    can only be loaded by updating that very record: inserting it aborts on the
    unique constraint of the name, and attaching it to another record would
    rename an in-use record onto that name.
    """
    if not Model._fields.get("name"):
        return 0
    by_name = {}
    for xml_name, values in rows.items():
        row_name = values.get("name")
        if row_name and xml_name in wanted:
            by_name.setdefault(row_name, []).append(xml_name)
    if not by_name:
        return 0
    attached = 0
    for record in Model.search([("name", "in", list(by_name))]):
        for xml_name in by_name.get(record.name, []):
            if xml_name not in wanted:
                continue
            _create_xml_id(DataModel, module, Model._name, xml_name, record.id)
            wanted.discard(xml_name)
            attached += 1
    return attached


def _attach_by_convention(Model, DataModel, module, rows, wanted):
    """Attach the xml_ids the mixin convention gives to the orphan records."""
    attached = 0
    for record in Model.get_records_without_xmlid():
        try:
            name = record._get_xml_id_name()
        except Exception:  # noqa: BLE001 - a single record must not abort
            _logger.exception("xml_id convention failed on %s", record)
            continue
        if not name or name not in wanted:
            continue
        target_name = (rows.get(name) or {}).get("name")
        taken = (
            target_name
            and Model._fields.get("name")
            and Model.search_count(
                [("name", "=", target_name), ("id", "!=", record.id)]
            )
        )
        if taken:
            # never rename a record onto a value another record already holds
            # (the tax table has a unique constraint on `name`)
            _logger.info(
                "%s: keep %s untouched, the official %r is held by another record",
                Model._name,
                name,
                target_name,
            )
            continue
        _create_xml_id(DataModel, module, Model._name, name, record.id)
        wanted.discard(name)
        attached += 1
        if not wanted:
            break
    return attached


def _attach_declared_xml_ids(cr, module, fname, csvcontent, model):
    """Map the xml_ids declared by a data file onto the existing orphan records.

    Only models implementing the editable-data mixin are concerned: their
    ``_get_xml_id_name()`` gives the very name the data file uses, so an
    existing record can be recognised without guessing from the CSV columns.
    Best effort: any failure is logged and the import proceeds as before.
    """
    env = api.Environment(cr, SUPERUSER_ID, {})
    try:
        Model = env[model].sudo()
    except KeyError:
        return
    if not hasattr(Model, "get_records_without_xmlid") or not hasattr(
        Model, "_get_xml_id_name"
    ):
        return
    try:
        rows = _declared_rows(csvcontent)
        wanted = _missing_xml_ids(env, module, rows)
        if not wanted:
            return
        DataModel = env["ir.model.data"].sudo()
        attached = _attach_by_name(Model, DataModel, module, rows, wanted)
        attached += _attach_by_convention(Model, DataModel, module, rows, wanted)
        _logger.info(
            "%s: attached %s existing records to the xml_ids declared by %s"
            " (%s still unmatched)",
            Model._name,
            attached,
            fname,
            len(wanted),
        )
    except Exception:  # noqa: BLE001 - never break a data load because of this
        _logger.exception("could not pre-attach the xml_ids declared by %s", fname)


convert_csv_import._original_method = convert.convert_csv_import
convert.convert_csv_import = convert_csv_import
