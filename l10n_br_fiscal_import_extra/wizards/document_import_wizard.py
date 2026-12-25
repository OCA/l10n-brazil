# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""Import wizard specialization for the extra fiscal documents."""

import logging
from collections import Counter

from erpbrasil.base.fiscal.cnpj_cpf import validar_cnpj, validar_cpf

from odoo import Command, _, api, models
from odoo.exceptions import UserError

from ..models.importers import IMPORTERS
from ..models.importers.base import UnsupportedEdocPurpose

_logger = logging.getLogger(__name__)

_EXTRA_DOCUMENT_FIELDS = (
    "consumption_class_code",
    "connection_type",
    "tension_group_code",
    "injected_energy",
    "other_deductions",
    "amount_untaxed_services",
    "amount_third_party",
    "billing_competence",
    "billing_number",
    "billing_due_date",
    "utility_contract",
)

_DECLARED_TAX_FIELDS = (
    "icms_base",
    "icms_percent",
    "icms_value",
    "icms_reduction",
    "icmsst_base",
    "icmsst_value",
    "icmsfcp_value",
    "icmsfcpst_value",
    "pis_base",
    "pis_percent",
    "pis_value",
    "cofins_base",
    "cofins_percent",
    "cofins_value",
    "pis_wh_value",
    "cofins_wh_value",
    "csll_wh_value",
    "irpj_wh_base",
    "irpj_wh_value",
    "ibs_base",
    "ibs_percent",
    "ibs_value",
    "cbs_base",
    "cbs_percent",
    "cbs_value",
)

_EXTRA_LINE_AMOUNT_FIELDS = (
    "discount_value",
    "other_value",
)


class DocumentImportWizard(models.TransientModel):
    _inherit = "l10n_br_fiscal.document.import.wizard"

    @api.model
    def _detect_binding(self, binding):
        """Dispatch on the nfelib binding root class name."""
        importer = IMPORTERS.get(type(binding).__name__)
        if importer:
            return self._detect_document_type(importer.document_type_code)
        return super()._detect_binding(binding)

    @api.model
    def _extra_importer(self, binding):
        return IMPORTERS.get(type(binding).__name__)

    def _extra_document_vals(self, importer, binding):
        """Document values, turning unsupported purposes into a UserError."""
        try:
            return importer.document_vals(binding)
        except UnsupportedEdocPurpose as exc:
            raise UserError(
                _(
                    "This document has a purpose with no equivalent in "
                    "Odoo (%(purpose)s); it cannot be imported.",
                    purpose=str(exc),
                )
            ) from exc

    def _extra_search_partner(self, document=None, name=None):
        """Search partners without rejecting invalid sample CNPJ/CPF numbers."""
        if document and (validar_cnpj(document) or validar_cpf(document)):
            return self._search_partner(cnpj=document)
        return self._search_partner(legal_name=name, name=name)

    def _extract_binding_data(self, binding):
        importer = self._extra_importer(binding)
        if not importer:
            return super()._extract_binding_data(binding)

        vals = self._extra_document_vals(importer, binding)
        key = importer.parse_key(vals["key"])
        self.document_key = vals["key"]
        self.document_number = key["number"].lstrip("0") or "0"
        self.document_serie = key["serie"].lstrip("0") or "0"
        self.issuer_cnpj = vals["issuer_doc"]
        self.issuer_legal_name = vals["issuer_name"]
        self.issuer_name = vals["issuer_fantasy"]
        self.issuer_partner_id = self._extra_search_partner(
            vals["issuer_doc"], vals["issuer_name"]
        )
        self.partner_id = self.issuer_partner_id
        self.destination_cnpj = vals["dest_doc"]
        self.destination_name = vals["dest_name"]
        self.destination_partner_id = self._extra_search_partner(
            vals["dest_doc"], vals["dest_name"]
        )
        self.amount_total = vals["amount_total"]

        line_vals = importer.line_vals(binding)
        cfops = [line["cfop_code"] for line in line_vals if line["cfop_code"]]
        if not self.fiscal_operation_id and cfops:
            common_cfop = Counter(cfops).most_common(1)[0][0]
            self.fiscal_operation_id = self._find_fiscal_operation(
                common_cfop, None, self.fiscal_operation_type
            )
        self._create_extra_imported_products(line_vals, importer)
        return None

    def _match_extra_product(self, line_vals):
        supplier = self.env["product.supplierinfo"].search(
            [
                ("partner_id", "=", self.issuer_partner_id.id),
                ("product_code", "=", line_vals["product_code"]),
            ],
            limit=1,
        )
        if supplier:
            return (
                supplier.product_id or supplier.product_tmpl_id.product_variant_ids[:1]
            )
        return self.env["product.product"].search(
            [("default_code", "=", line_vals["product_code"])], limit=1
        )

    def _match_extra_uom(self, line_vals, importer):
        xml_code = line_vals["umed_code"]
        mapped_code = importer.umed_uom_map.get(xml_code)
        uom = self._match_uom_by_code(mapped_code, xml_code)
        # The numeric uMed enums are not UNECE codes. Until their official
        # de-para is configured, Units is a safe and explicit fallback.
        return uom or self.env.ref("uom.product_uom_unit")

    def _create_extra_imported_products(self, lines_vals, importer):
        wizard_lines = self.env["l10n_br_fiscal.document.import.wizard.line"]
        for vals in lines_vals:
            product = self._match_extra_product(vals)
            uom = self._match_extra_uom(vals, importer)
            wizard_lines |= wizard_lines.create(
                {
                    "import_xml_id": self.id,
                    "product_name": vals["name"],
                    "product_code": vals["product_code"],
                    "cfop_xml": vals["cfop_code"],
                    "product_id": product.id,
                    "uom_internal": uom.id,
                    "uom_com": vals["umed_code"],
                    "quantity_com": vals["quantity"],
                    "price_unit_com": vals["price_unit"],
                    "total": vals["total"],
                }
            )
        self.imported_products_ids = [Command.set(wizard_lines.ids)]

    def _find_extra_cst(self, code, tax_domain):
        if not code:
            return self.env["l10n_br_fiscal.cst"]
        return self.env["l10n_br_fiscal.cst"].search(
            [("code", "=", code), ("tax_domain", "=", tax_domain)], limit=1
        )

    def _prepare_extra_document_line(self, vals, wizard_line):
        product = wizard_line.product_id
        if not product and self.allow_product_creation:
            uom = wizard_line.uom_internal
            product = self.env["product.product"].create(
                {
                    "name": vals["name"],
                    "default_code": vals["product_code"],
                    "purchase_ok": True,
                    "uom_id": uom.id,
                    "uom_po_id": uom.id,
                }
            )
            wizard_line.product_id = product
        if not product:
            raise UserError(
                _(
                    "No product matched XML code %(code)s (%(name)s). "
                    "Map it on the wizard or enable product creation.",
                    code=vals["product_code"],
                    name=vals["name"],
                )
            )

        cfop_code = self._counterpart_cfop_code(
            vals["cfop_code"], self.fiscal_operation_type
        )
        cfop = self.env["l10n_br_fiscal.cfop"].search(
            [("code", "=", cfop_code)], limit=1
        )
        line_vals = {
            "name": vals["name"],
            "product_id": product.id,
            "uom_id": wizard_line.uom_internal.id,
            "quantity": vals["quantity"],
            "price_unit": vals["price_unit"],
            "classification_code": vals["classification_code"],
            "cfop_id": cfop.id,
            "fiscal_operation_type": self.fiscal_operation_type,
        }
        for field_name in _EXTRA_LINE_AMOUNT_FIELDS:
            if field_name in vals:
                line_vals[field_name] = vals[field_name]
        fiscal_tax_ids = []
        for domain in ("icms", "pis", "cofins", "ibs", "cbs"):
            cst = self._find_extra_cst(vals.get(f"{domain}_cst_code"), domain)
            line_vals[f"{domain}_cst_id"] = cst.id
            fiscal_tax = self._match_extra_fiscal_tax(vals, domain, cst)
            if fiscal_tax:
                line_vals[f"{domain}_tax_id"] = fiscal_tax.id
                fiscal_tax_ids.append(fiscal_tax.id)
        if fiscal_tax_ids:
            line_vals["fiscal_tax_ids"] = [Command.set(fiscal_tax_ids)]
        classification_code = vals.get("tax_classification_code")
        if classification_code:
            classification = self.env["l10n_br_fiscal.tax.classification"].search(
                [("code", "=", classification_code)], limit=1
            )
            if classification:
                line_vals["tax_classification_id"] = classification.id
        for field_name in _DECLARED_TAX_FIELDS:
            if field_name in vals:
                line_vals[field_name] = vals[field_name]
        return line_vals

    def _match_extra_fiscal_tax(self, vals, kind, cst):
        """Match an existing l10n_br_fiscal.tax for a declared tax.

        Same search strategy as l10n_br_nfe's _import_tax_attrs: tax group +
        declared percent (+ in-CST + ICMS base reduction), falling back to
        the "<kind> NT" tax. Unlike NFe imports, no fiscal tax is CREATED
        here: the declared base/percent/value still books the SPED amounts,
        and the tax record is only a traceability hint.
        """
        tax_group = self.env.ref(
            f"l10n_br_fiscal.tax_group_{kind}", raise_if_not_found=False
        )
        if not tax_group:
            return self.env["l10n_br_fiscal.tax"]
        domain = [("tax_group_id", "=", tax_group.id)]
        percent = vals.get(f"{kind}_percent")
        if percent:
            domain.append(("percent_amount", "=", percent))
        domain_with_cst = None
        if cst:
            cst_field = f"cst_{self.fiscal_operation_type or 'in'}_id"
            domain_with_cst = domain + [(cst_field, "=", cst.id)]
        tax = self.env["l10n_br_fiscal.tax"]
        reduction = vals.get("icms_reduction") if kind == "icms" else None
        if reduction:
            tax = tax.search(
                (domain_with_cst or domain) + [("percent_reduction", "=", reduction)],
                limit=1,
            )
        if not tax and domain_with_cst:
            tax = tax.search(domain_with_cst, limit=1)
        if not tax:
            tax = tax.search(domain, limit=1)
        if not tax:
            tax = self.env.ref(
                f"l10n_br_fiscal.tax_{kind}_nt", raise_if_not_found=False
            )
        return tax

    def _create_edoc_from_file(self):
        binding = self._parse_file()
        importer = self._extra_importer(binding)
        if not importer:
            return super()._create_edoc_from_file()

        if not self.document_type_id:
            self._detect_binding(binding)
        vals = self._extra_document_vals(importer, binding)
        if not self.issuer_partner_id:
            self.issuer_partner_id = self._extra_search_partner(
                vals["issuer_doc"], vals["issuer_name"]
            )
        if not self.issuer_partner_id:
            raise UserError(
                _("Create or map the issuer partner before importing the document.")
            )

        document_vals = {
            "company_id": self.company_id.id,
            "document_type_id": self.document_type_id.id,
            "document_key": vals["key"],
            "document_number": self.document_number,
            "document_serie": self.document_serie,
            "document_date": vals["document_date"],
            "issuer": "partner",
            "partner_id": self.issuer_partner_id.id,
            "imported_document": True,
            "fiscal_operation_id": self.fiscal_operation_id.id,
            "fiscal_operation_type": self.fiscal_operation_type or "in",
        }
        for field_name in _EXTRA_DOCUMENT_FIELDS:
            if vals.get(field_name) is not None:
                document_vals[field_name] = vals[field_name]

        lines_vals = importer.line_vals(binding)
        if len(self.imported_products_ids) != len(lines_vals):
            self._create_extra_imported_products(lines_vals, importer)
        document_vals["fiscal_line_ids"] = [
            Command.create(self._prepare_extra_document_line(line_vals, wizard_line))
            for line_vals, wizard_line in zip(
                lines_vals, self.imported_products_ids, strict=True
            )
        ]
        edoc = self.env["l10n_br_fiscal.document"].create(document_vals)

        for line in edoc.fiscal_line_ids:
            # Setting the operation may recompute price_unit from the product.
            price_unit = line.price_unit
            line.fiscal_operation_id = self.fiscal_operation_id
            line.price_unit = price_unit

        # edoc_purpose is a computed field (from the fiscal operation), so a
        # value passed on create is ignored; apply the purpose mapped from
        # the XML once the document exists.
        if edoc.edoc_purpose != vals["edoc_purpose"]:
            edoc.edoc_purpose = vals["edoc_purpose"]

        self.partner_id = edoc.partner_id
        self._attach_extra_original_xml(edoc)
        if self.fiscal_operation_type == "in":
            self.imported_products_ids._find_or_create_product_supplierinfo()
        return binding, edoc

    def _attach_extra_original_xml(self, edoc):
        attachment = self.env["ir.attachment"].create(
            {
                "name": f"{edoc.document_type_id.prefix}-{edoc.document_key}.xml",
                "datas": self.file,
                "description": _("Original imported fiscal document XML"),
                "res_model": "l10n_br_fiscal.document",
                "res_id": edoc.id,
            }
        )
        # original_xml_file_id belongs to l10n_br_fiscal_edi, which is an
        # optional dependency of this module.
        if "original_xml_file_id" in edoc._fields:
            edoc.original_xml_file_id = attachment
        return attachment
