# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""NF3e (Nota Fiscal de Energia Elétrica Eletrônica, modelo 66) importer."""

import logging

from nfelib.nf3e.bindings.v1_0 import nf3e_v1_00  # noqa: F401

from .base import (
    EDOC_PURPOSE_AJUSTE,
    EDOC_PURPOSE_NORMAL,
    DocumentImporter,
    declared_tax_vals,
    document_base_vals,
    enum_value,
    line_base_vals,
    to_date,
)

_logger = logging.getLogger(__name__)


class Nf3eImporter(DocumentImporter):
    """Importer of the NF3e energy document (modelo 66)."""

    document_type_code = "66"
    root_class_name = "Nf3E"
    key_prefix = "NF3e"
    inf_attr = "infNF3e"

    # The XSD only defines the codes, not their business unit descriptions.
    # TODO: map the NF3e uMed codes when the official unit table is available.
    umed_uom_map = {}

    # finNF3e: 1 normal, 2 substituição, 3 normal com ajuste.
    # Odoo has no substituição purpose: reject it instead of storing a
    # wrong code (2 would be Complementar).
    edoc_purpose_map = {
        "1": EDOC_PURPOSE_NORMAL,
        "2": None,
        "3": EDOC_PURPOSE_AJUSTE,
    }

    @classmethod
    def document_vals(cls, binding):
        inf = cls.inf(binding)
        vals = document_base_vals(
            binding,
            cls.inf_attr,
            cls.key_prefix,
            "finNF3e",
            cls.edoc_purpose_map,
        )
        access = inf.acessante
        billing = getattr(inf, "gFat", None)
        vals.update(
            {
                "consumption_class_code": enum_value(access.tpClasse),
                "connection_type": enum_value(access.tpFase),
                "tension_group_code": enum_value(access.tpGrpTensao),
                "utility_contract": access.idAcesso,
                "billing_competence": billing and billing.CompetFat,
                "billing_number": billing and getattr(billing, "nFat", None),
                "billing_due_date": billing and to_date(billing.dVencFat),
            }
        )
        return vals

    @classmethod
    def line_vals(cls, binding):
        lines = []
        for period in cls.inf(binding).NFdet:
            for det in period.det:
                item = getattr(det, "detItem", None)
                if item is None:
                    _logger.info(
                        "Skipping NF3e adjustment line %s (detItemAnt)",
                        getattr(det, "nItem", None),
                    )
                    continue
                vals = line_base_vals(item.prod)
                vals.update(declared_tax_vals(item.imposto))
                lines.append(vals)
        return lines
