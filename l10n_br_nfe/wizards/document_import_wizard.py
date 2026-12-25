# Copyright (C) 2021  Gabriel Cardoso de Faria - Kmee
# Copyright (C) 2022  Renan Hiroki Bastos - Kmee
# Copyright (C) 2023  Luiz Felipe do Divino - Kmee
# Copyright (C) 2023  Felipe Zago Rodrigues - Kmee
# Copyright (C) 2026  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from collections import Counter

from erpbrasil.base.fiscal.cnpj_cpf import formata

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.osv import expression

from odoo.addons.l10n_br_fiscal.constants.fiscal import MODELO_FISCAL_NFE


class DocumentImportWizard(models.TransientModel):
    _inherit = "l10n_br_fiscal.document.import.wizard"

    nat_op = fields.Char(string="Natureza da Operação")

    fiscal_observation = fields.Text(
        string="Fiscal Observation (SPED C195)",
        help="<infAdic> fiscal observations declared by the supplier "
        "(infAdFisco + obsFisco). Imported into the document's fiscal "
        "additional data and later exported to the SPED C195/0460 registers. "
        "You can edit it before importing.",
    )

    customer_observation = fields.Text(
        string="Complementary Observation",
        help="<infAdic> complementary observations (infCpl + obsCont).",
    )

    @api.model
    def _detect_binding(self, binding):
        """
        Register the import_xml NFe importer
        """
        if hasattr(binding, "infNFe") or hasattr(binding, "NFe"):
            return self._detect_document_type(MODELO_FISCAL_NFE)
        return super()._detect_binding(binding)

    def _extract_binding_data(self, binding):
        if hasattr(binding, "NFe"):
            binding = binding.NFe
        res = super()._extract_binding_data(binding)
        if self.document_type == MODELO_FISCAL_NFE:
            self._extract_key_information(binding.infNFe.Id[3:])
            infNFe = binding.infNFe
            self.nat_op = infNFe.ide.natOp
            self.amount_total = infNFe.total.ICMSTot.vNF
            self.fiscal_operation_id = self._find_fiscal_operation(
                self._most_common_cfop(infNFe),
                self.nat_op,
                self.fiscal_operation_type,
            )
            self._extract_observation_data(infNFe)
            self._create_imported_products_by_xml(binding)
        return res

    def _extract_observation_data(self, infNFe):
        """Surface the <infAdic> observations declared in the XML so the user
        can review (and adjust) them before they are imported for SPED C195."""
        infadic = getattr(infNFe, "infAdic", None)
        if infadic is None:
            self.fiscal_observation = False
            self.customer_observation = False
            return
        self.fiscal_observation = self._build_observation_text(infadic, fiscal=True)
        self.customer_observation = self._build_observation_text(infadic, fiscal=False)

    def _build_observation_text(self, infadic, fiscal=True):
        parts = []
        if fiscal:
            if getattr(infadic, "infAdFisco", None):
                parts.append(infadic.infAdFisco)
            for obs in getattr(infadic, "obsFisco", None) or []:
                if obs is not None:
                    parts.append(
                        f"{getattr(obs, 'xCampo', '')}: {getattr(obs, 'xTexto', '')}"
                    )
        else:
            if getattr(infadic, "infCpl", None):
                parts.append(infadic.infCpl)
            for obs in getattr(infadic, "obsCont", None) or []:
                if obs is not None:
                    parts.append(
                        f"{getattr(obs, 'xCampo', '')}: {getattr(obs, 'xTexto', '')}"
                    )
        return "\n".join(filter(None, parts))

    @api.model
    def _most_common_cfop(self, infNFe):
        """Return the CFOP shared by most of the NFe lines.

        A single NFe can mix CFOPs (e.g. a freight or one-off line), so
        picking the first line's CFOP is unreliable. The majority CFOP
        better represents the document's fiscal operation.
        """
        cfops = [det.prod.CFOP for det in infNFe.det if det.prod.CFOP]
        if not cfops:
            return False
        return Counter(cfops).most_common(1)[0][0]

    def _destination_partner_from_binding(self, binding):
        if self.document_type == MODELO_FISCAL_NFE:
            if hasattr(binding, "NFe"):
                binding = binding.NFe
            dest = binding.infNFe.dest
            dest_document = dest.CNPJ or dest.CPF
            self.destination_partner_id = self._search_partner(
                cnpj=dest_document,
                legal_name=dest.xNome,
            )
            self.issuer_legal_name = binding.infNFe.emit.xNome
            self.issuer_name = binding.infNFe.emit.xFant

            self.destination_cnpj = dest_document and formata(dest_document)
            self.destination_name = dest.xNome

    def _parse_file(self):
        binding = super()._parse_file()
        if hasattr(binding, "NFe"):
            binding = binding.NFe
        if self.document_type == MODELO_FISCAL_NFE:
            return self._edit_parsed_xml(binding)
        return binding

    def _check_xml_data(self, binding):
        document = self._document_key_from_binding(binding)
        nfe_model_code = self.env.ref("l10n_br_fiscal.document_55").code

        if document.modelo_documento != nfe_model_code:
            raise UserError(
                _(f"Incorrect fiscal document model! Accepted one is {nfe_model_code}")
            )

    def _create_imported_products_by_xml(self, binding):
        product_ids = []
        for product in binding.infNFe.det:
            product_ids.append(
                self.env["l10n_br_fiscal.document.import.wizard.line"]
                .create(self._prepare_imported_product_values(product))
                .id
            )

        self.imported_products_ids = [Command.set(product_ids)]

    def _prepare_imported_product_values(self, product):
        taxes = self._get_taxes_from_xml_product(product)
        supplier_id = self._search_product_supplier_by_product_code(product.prod.cProd)
        product_id = self._match_product(product.prod)
        uom_id = self._match_uom_by_code(product.prod.uCom, product.prod.uTrib)

        return {
            "product_name": product.prod.xProd,
            "product_code": product.prod.cProd,
            "ncm_xml": product.prod.NCM,
            "cfop_xml": product.prod.CFOP,
            "product_id": product_id and product_id.id or False,
            "icms_percent": taxes["pICMS"],
            "icms_value": taxes["vICMS"],
            "ipi_percent": taxes["pIPI"],
            "ipi_value": taxes["vIPI"],
            "uom_internal": uom_id.id,
            "uom_com": product.prod.uCom,
            "quantity_com": product.prod.qCom,
            "price_unit_com": product.prod.vUnCom,
            "uom_trib": product.prod.uTrib,
            "quantity_trib": product.prod.qTrib,
            "price_unit_trib": product.prod.vUnTrib,
            "total": product.prod.vProd,
            "import_xml_id": self.id,
            "product_supplier_id": supplier_id.id,
            "uom_conversion_factor": supplier_id.partner_uom_factor or 1,
            "inf_ad_prod": getattr(product, "infAdProd", "") or "",
            "cbenef": taxes["cBenef"],
            "pred_bc": taxes["pRedBC"],
            "vicms_deson": taxes["vICMSDeson"],
        }

    def _search_product_supplier_by_product_code(self, code):
        return self.env["product.supplierinfo"].search(
            [
                # the preview runs before the document, and so before the
                # partner, exist: only the issuer is known then
                ("partner_id", "=", (self.partner_id or self.issuer_partner_id).id),
                ("product_code", "=", code),
            ],
            limit=1,
        )

    def _get_product_by_supplier(self, code):
        supplier_id = self._search_product_supplier_by_product_code(code)
        if not supplier_id:
            return False

        if supplier_id.product_id:
            return supplier_id.product_id

        variant_ids = supplier_id.product_tmpl_id.product_variant_ids
        return variant_ids[0]

    def _match_product(self, xml_product):
        product_id = self._match_product_by_purchase(xml_product)
        if product_id:
            return product_id

        product_id = self._get_product_by_supplier(xml_product.cProd)
        if product_id:
            return product_id

        domain = []
        if hasattr(xml_product, "cProd") and xml_product.cProd:
            domain = expression.OR([domain, [("default_code", "=", xml_product.cProd)]])

        if hasattr(xml_product, "cEANTrib") and xml_product.cEANTrib != "SEM GTIN":
            domain = expression.OR([domain, [("barcode", "=", xml_product.cEANTrib)]])

        rec_id = False
        if domain:
            rec_id = self.env["product.product"].search(domain, limit=1)
        return rec_id

    def _match_product_by_purchase(self, xml_product):
        """Priority match from the referenced purchase order.

        When ``l10n_br_purchase`` is installed and the XML line references the
        buyer's purchase order (xPed / nItemPed), take the product from the
        matching purchase order line first: it is the most authoritative match
        since the buyer already stated which product was ordered.

        Soft dependency: no-op unless l10n_br_purchase is installed (it adds
        the partner_order / partner_order_line fields to purchase.order.line;
        core ``purchase`` alone does not provide them).
        """
        pol_model = self.env.get("purchase.order.line")
        if pol_model is None or "partner_order" not in pol_model._fields:
            return False
        xped = (getattr(xml_product, "xPed", "") or "").strip()
        if not xped:
            return False

        partner = self.partner_id.id
        pol = pol_model.sudo()
        nitemped = (getattr(xml_product, "nItemPed", "") or "").strip()

        # 1) exact agreed reference: xPed + nItemPed on the purchase order line
        if nitemped:
            line = pol.search(
                [
                    ("order_id.partner_id", "=", partner),
                    ("partner_order", "=", xped),
                    ("partner_order_line", "=", nitemped),
                ],
                limit=1,
            )
            if line:
                return line.product_id

        # 2) heuristic: narrow to the referenced order (partner_order on the
        # line, else the buyer PO name / vendor reference), then disambiguate
        # the line by the XML product code / barcode.
        lines = pol.search(
            [("order_id.partner_id", "=", partner), ("partner_order", "=", xped)]
        )
        if not lines:
            order = (
                self.env["purchase.order"]
                .sudo()
                .search(
                    [
                        ("partner_id", "=", partner),
                        "|",
                        ("partner_ref", "=", xped),
                        ("name", "=", xped),
                    ],
                    limit=1,
                )
            )
            lines = order.order_line
        if len(lines) == 1:
            return lines.product_id
        cprod = getattr(xml_product, "cProd", None)
        ean = getattr(xml_product, "cEANTrib", None)
        for line in lines:
            if cprod and line.product_id.default_code == cprod:
                return line.product_id
            if ean and ean != "SEM GTIN" and line.product_id.barcode == ean:
                return line.product_id
        return False

    def _get_taxes_from_xml_product(self, product):
        vICMS = 0
        pICMS = 0
        pIPI = 0
        vIPI = 0
        cBenef = ""
        pRedBC = 0.0
        vICMSDeson = 0.0
        icms_choice = None
        icms_tags = [tag for tag in dir(product.imposto.ICMS) if tag.startswith("ICMS")]
        for tag in icms_tags:
            if getattr(product.imposto.ICMS, tag) is not None:
                icms_choice = getattr(product.imposto.ICMS, tag)
        if icms_choice is None:
            return {
                "vICMS": vICMS,
                "pICMS": pICMS,
                "vIPI": vIPI,
                "pIPI": pIPI,
                "cBenef": cBenef,
                "pRedBC": pRedBC,
                "vICMSDeson": vICMSDeson,
            }
        if hasattr(icms_choice, "pICMS"):
            pICMS = icms_choice.pICMS
        if hasattr(icms_choice, "vICMS"):
            vICMS = icms_choice.vICMS
        if hasattr(icms_choice, "cBenef") and icms_choice.cBenef:
            cBenef = icms_choice.cBenef
        if hasattr(icms_choice, "pRedBC") and icms_choice.pRedBC:
            pRedBC = float(icms_choice.pRedBC)
        if hasattr(icms_choice, "vICMSDeson") and icms_choice.vICMSDeson:
            vICMSDeson = float(icms_choice.vICMSDeson)
        if hasattr(product.imposto.IPI, "IPITrib"):
            ipi_trib = product.imposto.IPI.IPITrib
            if hasattr(ipi_trib, "pIPI"):
                pIPI = ipi_trib.pIPI
            if hasattr(ipi_trib, "vIPI"):
                vIPI = ipi_trib.vIPI

        return {
            "vICMS": vICMS,
            "pICMS": pICMS,
            "vIPI": vIPI,
            "pIPI": pIPI,
            "cBenef": cBenef,
            "pRedBC": pRedBC,
            "vICMSDeson": vICMSDeson,
        }

    def _create_edoc_from_file(self):
        if self.document_type == MODELO_FISCAL_NFE:
            binding = self._parse_file()
            edoc = (
                self.env["l10n_br_fiscal.document"]
                .with_context(allow_product_creation=self.allow_product_creation)
                .import_binding_nfe(
                    binding,
                    edoc_type=self.fiscal_operation_type,
                )
            )
            edoc.document_type_id = self.env.ref("l10n_br_fiscal.document_55").id
            edoc.fiscal_operation_id = self.fiscal_operation_id
            wizard_lines_by_code = {
                w.product_code: w for w in self.imported_products_ids
            }
            for line in edoc.fiscal_line_ids:
                # Preserve the XML price_unit because setting
                # fiscal_operation_id triggers _compute_price_unit_fiscal
                # which would overwrite it with the product's list/cost price
                # (which is 0 when the product is created during import).
                price_unit = line.price_unit
                line.fiscal_operation_id = self.fiscal_operation_id
                line.price_unit = price_unit
                line.uom_id = line.uot_id
                if not line.uom_id:
                    # When the product was created during this import its uom
                    # was not resolved from the XML at line-creation time (the
                    # line compute ran before the product's units were set), so
                    # fall back to the unit the wizard matched from uCom/uTrib
                    # and align the created product's units with it.
                    wl = (
                        wizard_lines_by_code.get(line.product_id.default_code)
                        if line.product_id
                        else None
                    )
                    if wl and wl.uom_internal:
                        line.uom_id = wl.uom_internal
                        if not wl.product_id:
                            line.product_id.uom_id = wl.uom_internal
                            line.product_id.uom_po_id = wl.uom_internal

            if not self.partner_id:
                self.partner_id = edoc.partner_id

            # Reflect the (possibly adjusted) wizard observations into the
            # imported document so they persist for SPED C195.
            if self.fiscal_observation:
                edoc.manual_fiscal_additional_data = self.fiscal_observation
            if self.customer_observation:
                edoc.manual_customer_additional_data = self.customer_observation

            self._attach_original_nfe_xml_to_document(edoc)

            if self.fiscal_operation_type == "in":
                self.imported_products_ids._find_or_create_product_supplierinfo()

            return binding, edoc
        return super()._create_edoc_from_file()

    def _attach_original_nfe_xml_to_document(self, edoc):
        attachment = self.env["ir.attachment"].create(
            {
                "name": f"NFe-Importada-{edoc.document_key}.xml",
                "datas": self.file,
                "description": "XML NFe - Importada por XML",
                "res_model": "l10n_br_fiscal.document",
                "res_id": edoc.id,
            }
        )
        edoc.original_xml_file_id = attachment
        return attachment

    def _edit_parsed_xml(self, parsed_xml):
        for product_line in self.imported_products_ids.filtered("product_id"):
            internal_product = product_line.product_id
            for xml_product in parsed_xml.infNFe.det:
                if xml_product.prod.cProd == product_line.product_code:
                    xml_product.prod.cProd = internal_product.default_code
                    xml_product.prod.xProd = internal_product.name
                    xml_product.prod.cEAN = internal_product.barcode or "SEM GTIN"
                    xml_product.prod.cEANTrib = internal_product.barcode or "SEM GTIN"
                    xml_product.prod.uCom = product_line.uom_internal.code
                    xml_product.prod.uTrib = product_line.uom_internal.code
                    if product_line.new_cfop_id:
                        xml_product.prod.CFOP = product_line.new_cfop_id.code
        return parsed_xml


class DocumentImportWizardLine(models.TransientModel):
    """NFe specialization of the generic fiscal import wizard line.

    It only adds the NFe specific data: the commercial/tax unit split and
    the ICMS/IPI taxes read from the XML. It also injects the partner UoM
    de-para into the generated ``product.supplierinfo``.
    """

    _inherit = "l10n_br_fiscal.document.import.wizard.line"

    uom_trib = fields.Char(string="UOM Fiscal")

    quantity_trib = fields.Float()

    price_unit_trib = fields.Float(string="Fiscal Price Unit")

    icms_percent = fields.Char(string="Alíquota ICMS")

    icms_value = fields.Char(string="ICMS Value")

    ipi_percent = fields.Char(string="Alíquota IPI")

    ipi_value = fields.Char(string="IPI Value")

    inf_ad_prod = fields.Char(
        string="XML Item Observation",
        help="<det><infAdProd> declared by the supplier for this line.",
    )

    cbenef = fields.Char(
        string="XML Fiscal Benefit",
        help="<cBenef> declared by the supplier (Tabela 5.2 por UF); used for "
        "SPED C197 (COD_AJ).",
    )

    pred_bc = fields.Float(
        string="XML Base Reduction (pRedBC)",
        help="ICMS base reduction percentage declared by the supplier.",
    )

    vicms_deson = fields.Float(
        string="XML ICMS Relief (vICMSDeson)",
        help="ICMS relief (desoneração) value declared by the supplier.",
    )

    def _prepare_supplierinfo_vals(self):
        vals = super()._prepare_supplierinfo_vals()
        vals.update(
            {
                "partner_uom_id": self.uom_internal.id,
                "partner_uom_factor": self.uom_conversion_factor,
            }
        )
        return vals
