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

from datetime import datetime, timezone


def to_float(value):
    """Binding numeric tags are strings; convert, tolerant to empty."""
    if value in (None, ""):
        return 0.0
    return float(value)


def enum_value(value):
    """xsdata enum members carry their XSD code in .value; plain strs pass."""
    return getattr(value, "value", value)


def to_datetime(value):
    """Parse an XSD dateTime tag (str or already-parsed datetime) to UTC.

    Odoo stores datetimes as naive UTC: a zoned XSD value must be converted
    before dropping its tzinfo, not merely stripped.
    """
    if not value:
        return None
    if not isinstance(value, datetime):
        value = datetime.fromisoformat(value)
    if value.tzinfo is not None:
        value = value.astimezone(timezone.utc)
    return value.replace(tzinfo=None)


def to_date(value):
    dt = to_datetime(value)
    return dt.date() if dt else None


# l10n_br_fiscal EDOC_PURPOSE codes (duplicated to keep this package Odoo free)
EDOC_PURPOSE_NORMAL = "1"
EDOC_PURPOSE_AJUSTE = "3"


class UnsupportedEdocPurpose(ValueError):
    """The layout purpose has no equivalent in l10n_br_fiscal.edoc_purpose."""


def map_edoc_purpose(purpose, purpose_map, purpose_tag):
    """Map a layout purpose code to an l10n_br_fiscal edoc_purpose code.

    The utility layouts have their own finNFxxx codes whose meanings do not
    follow the NF-e finNFe codes used by edoc_purpose, so each importer must
    provide its own de-para. A purpose without an Odoo equivalent maps to
    None in ``purpose_map`` and is rejected explicitly.
    """
    code = enum_value(purpose)
    if code is None:
        return EDOC_PURPOSE_NORMAL
    try:
        mapped = purpose_map[code]
    except KeyError:
        raise UnsupportedEdocPurpose(f"{purpose_tag}={code}") from None
    if mapped is None:
        raise UnsupportedEdocPurpose(f"{purpose_tag}={code}")
    return mapped


def document_base_vals(binding, inf_attr, key_prefix, purpose_tag, purpose_map):
    """Extract the header fields shared by the utility/telco layouts."""
    inf = getattr(binding, inf_attr)
    ide = inf.ide
    emit = inf.emit
    dest = inf.dest
    key = (inf.Id or "").replace(key_prefix, "").strip()
    return {
        "key": key,
        "document_date": to_datetime(ide.dhEmi),
        "issuer_doc": emit.CNPJ,
        "issuer_name": emit.xNome,
        "issuer_fantasy": getattr(emit, "xFant", None),
        "dest_doc": getattr(dest, "CNPJ", None) or getattr(dest, "CPF", None),
        "dest_name": dest.xNome,
        "edoc_purpose": map_edoc_purpose(
            getattr(ide, purpose_tag, None), purpose_map, purpose_tag
        ),
        "amount_total": to_float(inf.total.vNF),
    }


def line_base_vals(prod):
    """Extract product and commercial values shared by all four layouts."""
    return {
        "name": prod.xProd,
        "product_code": prod.cProd,
        "cfop_code": getattr(prod, "CFOP", None),
        "umed_code": enum_value(getattr(prod, "uMed", None)),
        "quantity": to_float(prod.qFaturada),
        "price_unit": to_float(prod.vItem),
        "total": to_float(prod.vProd),
        "classification_code": prod.cClass,
    }


def declared_tax_vals(imposto):
    """Map the declared ICMS/PIS/COFINS/withholding values to Odoo names."""
    vals = {}
    for tag in ("ICMS00", "ICMS10", "ICMS20", "ICMS40", "ICMS51", "ICMS60", "ICMS90"):
        icms = getattr(imposto, tag, None)
        if icms is None:
            continue
        vals.update(
            {
                "icms_cst_code": enum_value(getattr(icms, "CST", None)) or tag[4:],
                "icms_base": to_float(getattr(icms, "vBC", None)),
                "icms_percent": to_float(getattr(icms, "pICMS", None)),
                "icms_value": to_float(getattr(icms, "vICMS", None)),
                "icms_reduction": to_float(getattr(icms, "pRedBC", None)),
                "icmsst_base": to_float(getattr(icms, "vBCST", None)),
                "icmsst_value": to_float(getattr(icms, "vICMSST", None)),
                "icmsfcp_value": to_float(getattr(icms, "vFCP", None)),
                "icmsfcpst_value": to_float(getattr(icms, "vFCPST", None)),
            }
        )
        break

    for tag, domain, percent_tag in (
        ("PIS", "pis", "pPIS"),
        ("COFINS", "cofins", "pCOFINS"),
    ):
        tax = getattr(imposto, tag, None)
        if tax is None:
            continue
        vals.update(
            {
                f"{domain}_cst_code": enum_value(getattr(tax, "CST", None)),
                f"{domain}_base": to_float(getattr(tax, "vBC", None)),
                f"{domain}_percent": to_float(getattr(tax, percent_tag, None)),
                f"{domain}_value": to_float(getattr(tax, f"v{tag}", None)),
            }
        )

    withheld = getattr(imposto, "retTrib", None)
    if withheld is not None:
        vals.update(
            {
                "pis_wh_value": to_float(getattr(withheld, "vRetPIS", None)),
                "cofins_wh_value": to_float(getattr(withheld, "vRetCofins", None)),
                "csll_wh_value": to_float(getattr(withheld, "vRetCSLL", None)),
                "irpj_wh_base": to_float(getattr(withheld, "vBCIRRF", None)),
                "irpj_wh_value": to_float(getattr(withheld, "vIRRF", None)),
            }
        )

    vals.update(declared_ibscbs_vals(getattr(imposto, "IBSCBS", None)))
    return vals


def declared_ibscbs_vals(ibscbs):
    """Map the declared IBS/CBS group to Odoo field names and codes.

    The group is optional and the gIBSCBS amounts are optional too: a
    declaration may only carry the CST and the cClassTrib classification.
    """
    if ibscbs is None:
        return {}
    cst_code = enum_value(getattr(ibscbs, "CST", None)) or "000"
    vals = {
        "ibs_cst_code": cst_code,
        "cbs_cst_code": cst_code,
    }
    class_trib = getattr(ibscbs, "cClassTrib", None)
    if class_trib:
        vals["tax_classification_code"] = class_trib
    gibscbs = getattr(ibscbs, "gIBSCBS", None)
    if gibscbs is None:
        return vals
    ibs_uf = getattr(gibscbs, "gIBSUF", None)
    cbs = getattr(gibscbs, "gCBS", None)
    base = to_float(getattr(gibscbs, "vBC", None))
    vals.update(
        {
            "ibs_base": base,
            "ibs_percent": to_float(getattr(ibs_uf, "pIBSUF", None)) if ibs_uf else 0.0,
            "ibs_value": to_float(getattr(ibs_uf, "vIBSUF", None)) if ibs_uf else 0.0,
            "cbs_base": base,
            "cbs_percent": to_float(getattr(cbs, "pCBS", None)) if cbs else 0.0,
            "cbs_value": to_float(getattr(cbs, "vCBS", None)) if cbs else 0.0,
        }
    )
    return vals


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
