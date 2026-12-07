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
        text = csvcontent.decode()
        reader = csv.reader(StringIO(text))
        header = next(reader)
        id_index = header.index("id") if "id" in header else 0
        declared = set()
        for row in reader:
            if len(row) > id_index:
                name = row[id_index].strip().strip('"')
                if name:
                    declared.add(name)
        if not declared:
            return
        # keep the values of each row: they are needed to refuse an attachment
        # that would make the existing record collide with another one
        rows = {
            row[id_index].strip().strip('"'): dict(zip(header, row))
            for row in csv.reader(StringIO(text))
            if len(row) > id_index and row[id_index].strip().strip('"')
        }
        DataModel = env["ir.model.data"].sudo()
        already = set(
            DataModel.search(
                [("module", "=", module), ("name", "in", list(declared))]
            ).mapped("name")
        )
        wanted = declared - already
        if not wanted:
            return
        attached = 0
        for record in Model.get_records_without_xmlid():
            try:
                name = record._get_xml_id_name()
            except Exception:  # noqa: BLE001 - a single record must not abort
                _logger.exception("xml_id convention failed on %s", record)
                continue
            if name and name in wanted:
                values = rows.get(name) or {}
                target_name = values.get("name")
                if target_name and Model._fields.get("name"):
                    # never rename a record onto a value another record already
                    # holds (the tax table has a unique constraint on `name`)
                    other = Model.search_count(
                        [("name", "=", target_name), ("id", "!=", record.id)]
                    )
                    if other:
                        _logger.info(
                            "%s: keep %s untouched, the official %r is held by"
                            " another record",
                            Model._name,
                            name,
                            target_name,
                        )
                        continue
                DataModel.create(
                    {
                        "module": module,
                        "name": name,
                        "model": Model._name,
                        "res_id": record.id,
                        "noupdate": True,
                    }
                )
                wanted.discard(name)
                attached += 1
                if not wanted:
                    break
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
