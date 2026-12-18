# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""NFAg (Nota Fiscal da Água e Saneamento Eletrônica, modelo 75) importer."""

from nfelib.nfag.bindings.v1_0 import nfag_v1_00  # noqa: F401

from .base import (
    EDOC_PURPOSE_NORMAL,
    DocumentImporter,
    declared_tax_vals,
    document_base_vals,
    line_base_vals,
    to_date,
)


class NfagImporter(DocumentImporter):
    """Importer of the NFAg water/sanitation document (modelo 75)."""

    document_type_code = "75"
    root_class_name = "Nfag"
    key_prefix = "NFAG"
    inf_attr = "infNFAg"

    # The XSD only defines the codes, not their business unit descriptions.
    # TODO: map the NFAg uMed codes when the official unit table is available.
    umed_uom_map = {}

    # finNFAg: 0 normal, 3 substituição (no Odoo equivalent).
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
            "finNFAg",
            cls.edoc_purpose_map,
        )
        connection = getattr(inf, "ligacao", None)
        billing = getattr(inf, "gFat", None)
        vals.update(
            {
                "utility_contract": connection
                and getattr(connection, "idLigacao", None),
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
            vals = line_base_vals(det.prod)
            # Current NFAg samples only declare IBS/CBS. The helper also
            # supports layouts that add the regular PIS/COFINS groups.
            vals.update(declared_tax_vals(det.imposto))
            lines.append(vals)
        return lines
