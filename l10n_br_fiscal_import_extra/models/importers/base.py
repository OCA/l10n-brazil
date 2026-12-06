# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""Base class of the pure-Python binding -> vals importers.

Each utility/telco document type (NF3e, NFAg, NFGas, NFCom...) gets ONE
importer class in this package. Importers are pure Python (no Odoo
dependency): they read an nfelib binding object and produce plain dicts.
The wizard (Odoo layer, see wizards/document_import_wizard.py) resolves
partners, fiscal operations, CFOPs, UoMs and CSTs from those dicts and
creates the l10n_br_fiscal.document.

This keeps the extraction logic testable without a database and makes
adding a new document type a one-file + one-registry-line change.
"""

from datetime import datetime


def to_float(value):
    """Binding numeric tags are strings; convert, tolerant to empty."""
    if value in (None, ""):
        return 0.0
    return float(value)


def enum_value(value):
    """xsdata enum members carry their XSD code in .value; plain strs pass."""
    return getattr(value, "value", value)


def to_datetime(value):
    """Parse an XSD dateTime tag (str or already-parsed datetime)."""
    if not value:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return datetime.fromisoformat(value).replace(tzinfo=None)


def to_date(value):
    dt = to_datetime(value)
    return dt.date() if dt else None


class DocumentImporter:
    """Extraction contract for one utility/telco fiscal document type."""

    # --- registry data -------------------------------------------------
    # l10n_br_fiscal.document.type code, e.g. "66" for NF3e
    document_type_code = None
    # nfelib binding root class name, e.g. "Nf3E" (used to dispatch)
    root_class_name = None
    # prefix of the Id attribute holding the 44 digit access key, e.g. "NF3e"
    key_prefix = None
    # attribute holding the infXXX node on the root binding, e.g. "infNF3e"
    inf_attr = None
    # map of the document-specific uMed enum codes to uom.uom.code
    # (uMed codes are numeric enums, meaningless across document types)
    umed_uom_map = {}

    @classmethod
    def inf(cls, binding):
        return getattr(binding, cls.inf_attr)

    @classmethod
    def key(cls, binding):
        """The 44-digit access key (without its document-type prefix)."""
        raw_key = getattr(cls.inf(binding), "Id", "") or ""
        return raw_key.replace(cls.key_prefix, "").strip()

    @classmethod
    def parse_key(cls, key):
        """Split a 44-digit access key (same layout as the NF-e key).

        erpbrasil's detectar_chave_edoc rejects the modelos of these
        documents, so we slice the key ourselves.
        """
        return {
            "uf_code": key[0:2],
            "issue_year_month": key[2:6],
            "issuer_doc": key[6:20],
            "model_code": key[20:22],
            "serie": key[22:25],
            "number": key[25:34],
        }

    @classmethod
    def document_vals(cls, binding):
        """Plain document values extracted from the binding.

        Returns a dict with the keys consumed by the wizard:
            key, number, serie, document_date, issuer_doc, issuer_name,
            issuer_fantasy, dest_doc, dest_name, edoc_purpose, amount_total,
            plus the optional extra fields of l10n_br_fiscal.document
            (consumption_class_code, connection_type, tension_group_code,
            billing_competence, billing_number, billing_due_date,
            utility_contract, injected_energy, other_deductions,
            amount_third_party, amount_untaxed_services).
        """
        raise NotImplementedError

    @classmethod
    def line_vals(cls, binding):
        """List of plain line dicts extracted from the binding.

        Each dict carries:
            name, product_code, cfop_code (or None), umed_code (or None),
            quantity, price_unit, total, classification_code,
            and the declared tax values under the Odoo field names:
            icms_cst_code, icms_base, icms_percent, icms_value,
            icms_reduction, icmsst_base, icmsst_value,
            icmsfcp_value, icmsfcpst_value,
            pis_cst_code, pis_base, pis_percent, pis_value,
            cofins_cst_code, cofins_base, cofins_percent, cofins_value,
            pis_wh_value, cofins_wh_value, csll_wh_value, irpj_wh_value.
        """
        raise NotImplementedError
