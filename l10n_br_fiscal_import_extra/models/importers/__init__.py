# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""Registry of the extra fiscal document importers.

Importing each importer module also imports its nfelib binding module,
which registers the binding dataclasses in the xsdata context so that
``XmlParser().from_bytes`` can resolve the document root class from the
XML namespace (sniff the binding tag to dispatch).

These binding modules only exist in recent nfelib versions (the extra
documents support may not be released yet). A missing binding module must
NOT break the registry of an otherwise working database: the importer is
simply skipped, and the import wizard falls back to the other specialized
importers (or raises "Importation not implemented" for that file).
"""

import importlib
import logging

_logger = logging.getLogger(__name__)

IMPORTERS = {}

for module_name, class_name in (
    ("nf3e", "Nf3eImporter"),
    ("nfag", "NfagImporter"),
    ("nfgas", "NfgasImporter"),
    ("nfcom", "NfcomImporter"),
):
    try:
        module = importlib.import_module(f"{__name__}.{module_name}")
    except ImportError:
        _logger.info(
            "nfelib bindings for %s are not available: its import is disabled.",
            module_name,
        )
        continue
    importer = getattr(module, class_name)
    # dispatch key: nfelib binding root class name -> importer class
    IMPORTERS[importer.root_class_name] = importer
