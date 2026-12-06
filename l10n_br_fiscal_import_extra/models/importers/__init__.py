# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""Registry of the extra fiscal document importers.

Importing each importer module also imports its nfelib binding module,
which registers the binding dataclasses in the xsdata context so that
``XmlParser().from_bytes`` can resolve the document root class from the
XML namespace (sniff the binding tag to dispatch).
"""

from . import nf3e
from . import nfag
from . import nfcom
from . import nfgas

# dispatch key: nfelib binding root class name -> importer class
IMPORTERS = {
    nf3e.Nf3eImporter.root_class_name: nf3e.Nf3eImporter,
    nfag.NfagImporter.root_class_name: nfag.NfagImporter,
    nfcom.NfcomImporter.root_class_name: nfcom.NfcomImporter,
    nfgas.NfgasImporter.root_class_name: nfgas.NfgasImporter,
}
