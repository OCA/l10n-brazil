# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""NFCom (Nota Fiscal de Comunicação/Telecom Eletrônica, modelo 62) importer."""

from nfelib.nfcom.bindings.v1_0 import nfcom_v1_00  # noqa: F401

from .base import (
    EDOC_PURPOSE_AJUSTE,
    EDOC_PURPOSE_NORMAL,
    DocumentImporter,
    declared_tax_vals,
    document_base_vals,
    line_base_vals,
    to_date,
    to_float,
)


class NfcomImporter(DocumentImporter):
    """Importer of the NFCom communication/telco document (modelo 62)."""

    document_type_code = "62"
    root_class_name = "Nfcom"
    key_prefix = "NFCom"
    inf_attr = "infNFCom"

    # The XSD only defines the codes, not their business unit descriptions.
    # TODO: map the NFCom uMed codes when the official unit table is available.
    umed_uom_map = {}

    # finNFCom: 0 normal, 3 substituição, 4 ajuste.
    # Odoo has no substituição purpose: reject it instead of storing a
    # wrong code (3 would be Ajuste). 4 maps to Ajuste.
    edoc_purpose_map = {
        "0": EDOC_PURPOSE_NORMAL,
        "3": None,
        "4": EDOC_PURPOSE_AJUSTE,
    }

    @classmethod
    def document_vals(cls, binding):
        inf = cls.inf(binding)
        vals = document_base_vals(
            binding,
            cls.inf_attr,
            cls.key_prefix,
            "finNFCom",
            cls.edoc_purpose_map,
        )
        subscriber = getattr(inf, "assinante", None)
        billing = getattr(inf, "gFat", None)
        vals.update(
            {
                "utility_contract": subscriber
                and getattr(subscriber, "nContrato", None),
                "billing_competence": billing and getattr(billing, "CompetFat", None),
                # NFCom gFat has no nFat tag in schema v1.00.
                "billing_number": None,
                "billing_due_date": billing
                and to_date(getattr(billing, "dVencFat", None)),
            }
        )
        return vals

    @classmethod
    def line_vals(cls, binding):
        lines = []
        for det in cls.inf(binding).det:
            if det.prod is None or det.imposto is None:
                continue
            vals = line_base_vals(det.prod)
            vals.update(
                {
                    "discount_value": to_float(getattr(det.prod, "vDesc", None)),
                    "other_value": to_float(getattr(det.prod, "vOutro", None)),
                }
            )
            vals.update(declared_tax_vals(det.imposto))
            lines.append(vals)
        return lines
