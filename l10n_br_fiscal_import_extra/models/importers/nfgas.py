# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""NFGas (Nota Fiscal de Gás Canalizado Eletrônica, modelo 76) importer."""

import logging

from nfelib.nfgas.bindings.v1_0 import nfgas_v1_00  # noqa: F401

from .base import (
    EDOC_PURPOSE_NORMAL,
    DocumentImporter,
    declared_tax_vals,
    document_base_vals,
    enum_value,
    line_base_vals,
    to_date,
)

_logger = logging.getLogger(__name__)


class NfgasImporter(DocumentImporter):
    """Importer of the NFGas piped-gas document (modelo 76)."""

    document_type_code = "76"
    root_class_name = "Nfgas"
    key_prefix = "NFGas"
    inf_attr = "infNFGas"

    # The XSD only defines the codes, not their business unit descriptions.
    # TODO: map the NFGas uMed codes when the official unit table is available.
    umed_uom_map = {}

    # finNFGas: 0 normal, 3 substituição (no Odoo equivalent).
    edoc_purpose_map = {
        "0": EDOC_PURPOSE_NORMAL,
        "3": None,
    }

    @classmethod
    def document_vals(cls, binding):
        inf = cls.inf(binding)
        vals = document_base_vals(
            binding,
            cls.inf_attr,
            cls.key_prefix,
            "finNFGas",
            cls.edoc_purpose_map,
        )
        installation = getattr(inf, "instalacao", None)
        billing = getattr(inf, "gFat", None)
        vals.update(
            {
                "utility_contract": installation
                and (
                    getattr(installation, "idInstalacao", None)
                    or getattr(installation, "nContrato", None)
                ),
                "consumption_class_code": installation
                and enum_value(getattr(installation, "tpClasse", None)),
                "billing_competence": billing and getattr(billing, "CompetFat", None),
                "billing_number": billing and getattr(billing, "nFat", None),
                "billing_due_date": billing
                and to_date(getattr(billing, "dVencFat", None)),
            }
        )
        return vals

    @classmethod
    def line_vals(cls, binding):
        lines = []
        for det in cls.inf(binding).det:
            item = getattr(det, "gNormal", None)
            if item is None:
                _logger.info(
                    "Skipping NFGas aggregator/adjustment line %s",
                    getattr(det, "nItem", None),
                )
                continue
            vals = line_base_vals(item.prod)
            vals.update(declared_tax_vals(item.imposto))
            lines.append(vals)
        return lines
