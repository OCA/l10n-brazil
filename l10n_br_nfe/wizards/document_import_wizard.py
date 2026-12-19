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

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    MODELO_FISCAL_NFE,
    TAX_FRAMEWORK,
    TAX_FRAMEWORK_SIMPLES_ALL,
)


class DocumentImportWizard(models.TransientModel):
    _inherit = "l10n_br_fiscal.document.import.wizard"

    imported_products_ids = fields.One2many(
        string="Imported Products",
        comodel_name="l10n_br_nfe.import_xml.products",
        inverse_name="import_xml_id",
    )

    nat_op = fields.Char(string="Natureza da Operação")

    created_product_operation_line_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation.line",
        string="Default Operation Line of New Products",
        domain="[('fiscal_operation_id', '=', fiscal_operation_id),"
        " ('product_type', '!=', False)]",
        help="Operation line proposed for the XML items that match no product."
        " The XML only tells why the issuer sold the goods, not why the company"
        " bought them: the product created for the item gets the product fiscal"
        " type of the line (resale, use and consumption, fixed asset...), so"
        " the bill gets that line and its CFOP. Change it item by item in the"
        " products list below when the purchase mixes purposes.",
    )

    # A supplier missing from the database is created by the import with the
    # default (non contributor) fiscal profile: the NFe does not carry the
    # issuer's indIEDest. The wizard suggests the profile from the issuer's IE
    # and CRT and lets the user confirm or change it before importing.
    issuer_ie = fields.Char(string="Issuer State Tax Number", readonly=True)
    issuer_crt = fields.Selection(
        selection=TAX_FRAMEWORK, string="Issuer Tax Framework", readonly=True
    )
    issuer_fiscal_profile_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.partner.profile",
        string="Supplier Fiscal Profile",
        domain="[('is_company', '=', True)]",
        help="Fiscal profile of the supplier that the import creates. It is"
        " suggested from the issuer's state tax number (IE) and tax framework"
        " (CRT) of the XML: check it before importing.",
    )
    issuer_suggested_profile_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.partner.profile",
        readonly=True,
    )
    show_issuer_fiscal_profile = fields.Boolean(
        compute="_compute_issuer_profile_warning"
    )
    issuer_profile_warning = fields.Char(compute="_compute_issuer_profile_warning")

    @api.depends(
        "file",
        "fiscal_operation_type",
        "issuer_partner_id",
        "issuer_fiscal_profile_id",
        "issuer_suggested_profile_id",
        "issuer_ie",
        "issuer_crt",
    )
    def _compute_issuer_profile_warning(self):
        regimes = dict(self._fields["issuer_crt"]._description_selection(self.env))
        for wizard in self:
            show = bool(
                wizard.file
                and wizard.document_type == MODELO_FISCAL_NFE
                and wizard.fiscal_operation_type == "in"
                and not wizard.issuer_partner_id
            )
            wizard.show_issuer_fiscal_profile = show
            profile = wizard.issuer_fiscal_profile_id
            suggested = wizard.issuer_suggested_profile_id
            if not show:
                warning = False
            elif profile and profile == suggested:
                warning = _(
                    "Supplier not registered: it will be created with the"
                    " %(profile)s profile, suggested by the document (state tax"
                    " number %(ie)s, %(regime)s). Check it before importing.",
                    profile=profile.name,
                    ie=wizard.issuer_ie,
                    regime=regimes.get(wizard.issuer_crt, "-").split(" - ", 1)[-1],
                )
            elif profile:
                warning = _(
                    "Supplier not registered: it will be created with the"
                    " %(profile)s profile, chosen by you.",
                    profile=profile.name,
                )
            else:
                warning = _(
                    "Supplier not registered: the document does not allow"
                    " suggesting the fiscal profile, so it will be created with"
                    " the default profile. Check the profile on the supplier"
                    " after importing."
                )
            wizard.issuer_profile_warning = warning

    @api.model
    def _suggest_issuer_fiscal_profile(self, ie, crt):
        """Fiscal profile of an NFe issuer from its IE and CRT.

        The issuer of an NFe (model 55) has a state tax number (digits) or
        ISENTO, and the CRT tells whether it is in the Simples Nacional.
        """
        ie = (ie or "").strip().upper()
        simples = crt in TAX_FRAMEWORK_SIMPLES_ALL
        if ie == "ISENTO":
            xmlid = (
                "partner_fiscal_profile_sni"
                if simples
                else "partner_fiscal_profile_int"
            )
        elif ie.isdigit():
            xmlid = (
                "partner_fiscal_profile_snc"
                if simples
                else "partner_fiscal_profile_cnt"
            )
        else:
            return self.env["l10n_br_fiscal.partner.profile"]
        return (
            self.env.ref(f"l10n_br_fiscal.{xmlid}", raise_if_not_found=False)
            or (self.env["l10n_br_fiscal.partner.profile"])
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
            self._create_imported_products_by_xml(binding)
        return res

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
            emit = binding.infNFe.emit
            self.issuer_legal_name = emit.xNome
            self.issuer_name = emit.xFant
            crt = getattr(emit.CRT, "value", emit.CRT)
            self.issuer_ie = emit.IE
            self.issuer_crt = str(crt) if crt else False
            suggested = self.env["l10n_br_fiscal.partner.profile"]
            if self.fiscal_operation_type == "in" and not self.issuer_partner_id:
                suggested = self._suggest_issuer_fiscal_profile(
                    emit.IE, self.issuer_crt
                )
            self.issuer_suggested_profile_id = suggested
            self.issuer_fiscal_profile_id = suggested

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
                self.env["l10n_br_nfe.import_xml.products"]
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

        domains = []
        if hasattr(xml_product, "cProd") and xml_product.cProd:
            domains.append([("default_code", "=", xml_product.cProd)])

        if hasattr(xml_product, "cEANTrib") and xml_product.cEANTrib != "SEM GTIN":
            domains.append([("barcode", "=", xml_product.cEANTrib)])

        rec_id = False
        if domains:
            domain = expression.OR(domains)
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
        icms_choice = None
        icms_tags = [tag for tag in dir(product.imposto.ICMS) if tag.startswith("ICMS")]
        for tag in icms_tags:
            if getattr(product.imposto.ICMS, tag) is not None:
                icms_choice = getattr(product.imposto.ICMS, tag)
        if hasattr(icms_choice, "pICMS"):
            pICMS = icms_choice.pICMS
        if hasattr(icms_choice, "vICMS"):
            vICMS = icms_choice.vICMS
        if hasattr(product.imposto.IPI, "IPITrib"):
            ipi_trib = product.imposto.IPI.IPITrib
            if hasattr(ipi_trib, "pIPI"):
                pIPI = ipi_trib.pIPI
            if hasattr(ipi_trib, "vIPI"):
                vIPI = ipi_trib.vIPI

        return {"vICMS": vICMS, "pICMS": pICMS, "vIPI": vIPI, "pIPI": pIPI}

    @api.onchange("created_product_operation_line_id")
    def _onchange_created_product_operation_line_id(self):
        for item in self.imported_products_ids:
            if not item.product_id:
                item.operation_line_id = self.created_product_operation_line_id

    @api.onchange("fiscal_operation_id")
    def _onchange_fiscal_operation_id_operation_lines(self):
        line = self.created_product_operation_line_id
        if line and line.fiscal_operation_id != self.fiscal_operation_id:
            self.created_product_operation_line_id = False
            self._onchange_created_product_operation_line_id()

    def _created_product_fiscal_types(self):
        """Product fiscal type of the products the import creates, by XML
        product code, taken from the operation line chosen for each item."""
        return {
            item.product_code: item.operation_line_id.product_type
            for item in self.imported_products_ids
            if not item.product_id and item.operation_line_id.product_type
        }

    def _create_edoc_from_file(self):
        if (
            self.document_type == MODELO_FISCAL_NFE
            and self.fiscal_operation_type == "in"
            and not self.issuer_partner_id
            and self.issuer_fiscal_profile_id
        ):
            last_partner = self.env["res.partner"].search([], order="id desc", limit=1)
            binding, edoc = self._create_edoc_from_file_nfe()
            partner = edoc.partner_id
            if partner and partner.id > last_partner.id:
                self._apply_issuer_fiscal_profile(partner)
            return binding, edoc
        return self._create_edoc_from_file_nfe()

    def _apply_issuer_fiscal_profile(self, partner):
        """Set the profile chosen in the wizard on the supplier created by the
        import, keeping the tax framework (CRT) read from the XML."""
        crt = partner.tax_framework
        partner.fiscal_profile_id = self.issuer_fiscal_profile_id
        if crt and partner.tax_framework != crt:
            partner.tax_framework = crt

    def _create_edoc_from_file_nfe(self):
        if self.document_type == MODELO_FISCAL_NFE:
            binding = self._parse_file()
            edoc = (
                self.env["l10n_br_fiscal.document"]
                .with_context(
                    allow_product_creation=self.allow_product_creation,
                    import_product_fiscal_types=self._created_product_fiscal_types(),
                )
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


# TODO transform that into a generic l10n_br_fiscal.document.line.import.wizard
# as proposed https://github.com/OCA/l10n-brazil/pull/3546
# https://github.com/kmee/l10n-brazil/blob/14.0-refactor-import-edoc
# /l10n_br_nfe/wizards/document_line_import_wizard.py
class NfeImportProducts(models.TransientModel):
    _name = "l10n_br_nfe.import_xml.products"
    _description = "Import XML NFe Products"

    product_name = fields.Char()

    uom_com = fields.Char(string="UOM Comercial")

    quantity_com = fields.Float(string="Comercial Quantity")

    price_unit_com = fields.Float(string="Comercial Price Unit")

    uom_trib = fields.Char(string="UOM Fiscal")

    quantity_trib = fields.Float()

    price_unit_trib = fields.Float(string="Fiscal Price Unit")

    total = fields.Float()

    import_xml_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document.import.wizard"
    )

    product_code = fields.Char(string="XML Product Code")

    product_id = fields.Many2one(
        comodel_name="product.product",
        string="Product Internal Reference",
    )

    product_supplier_id = fields.Many2one(
        comodel_name="product.supplierinfo",
        string="Product Supplier",
    )

    uom_internal = fields.Many2one(
        comodel_name="uom.uom",
        help="Internal UoM, equivalent to the comercial one in the document",
    )

    ncm_xml = fields.Char(string="XML NCM Code")

    ncm_internal = fields.Char(
        related="product_id.ncm_id.code",
        string="Internal NCM Code",
    )

    cfop_xml = fields.Char(string="XML CFOP")

    new_cfop_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cfop",
        string="Change CFOP",
    )

    operation_line_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation.line",
        string="Operation Line",
        help="Purpose of the purchase of this item. The product created for it"
        " gets the product fiscal type of the line.",
    )

    icms_percent = fields.Char(string="Alíquota ICMS")

    icms_value = fields.Char(string="ICMS Value")

    ipi_percent = fields.Char(string="Alíquota IPI")

    ipi_value = fields.Char(string="IPI Value")

    imported_partner_id = fields.Many2one(related="import_xml_id.partner_id")

    uom_conversion_factor = fields.Float(string="UOM Conversion Factor", default=1)

    def _find_or_create_product_supplierinfo(self):
        for product in self:
            if not product.product_id:
                continue

            if not product.product_supplier_id:
                product._create_product_supplier()
            else:
                product._update_product_supplier()

    def _create_product_supplier(self):
        if self.uom_internal:
            price = self.uom_internal._compute_price(
                self.price_unit_com, self.product_id.uom_id
            )
        else:
            price = self.product_id.lst_price

        # The de-para memory is a by-product of the import: the fiscal profile
        # that runs it has no purchase (product.supplierinfo) access rights.
        self.product_supplier_id = (
            self.env["product.supplierinfo"]
            .sudo()
            .create(
                {
                    "product_id": self.product_id.id,
                    "product_name": self.product_name,
                    "product_code": self.product_code,
                    "price": price,
                    "partner_id": self.imported_partner_id.id,
                    "partner_uom_id": self.uom_internal.id,
                    "partner_uom_factor": self.uom_conversion_factor,
                }
            )
        )
        self.product_id.sudo().write(
            {"seller_ids": [Command.link(self.product_supplier_id.id)]}
        )

    def _update_product_supplier(self):
        self.product_supplier_id.sudo().write(
            {
                "product_id": self.product_id.id,
                "product_name": self.product_name,
                "product_code": self.product_code,
                "price": self.uom_internal._compute_price(
                    self.price_unit_com, self.product_id.uom_id
                ),
                "partner_uom_id": self.uom_internal.id,
                "partner_uom_factor": self.uom_conversion_factor,
            }
        )
