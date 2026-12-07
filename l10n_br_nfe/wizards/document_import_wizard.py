# Copyright (C) 2021  Gabriel Cardoso de Faria - Kmee
# Copyright (C) 2022  Renan Hiroki Bastos - Kmee
# Copyright (C) 2023  Luiz Felipe do Divino - Kmee
# Copyright (C) 2023  Felipe Zago Rodrigues - Kmee
# Copyright (C) 2026  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from collections import Counter, defaultdict, deque

from erpbrasil.base.fiscal.cnpj_cpf import formata
from markupsafe import Markup

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.osv import expression

from odoo.addons.l10n_br_fiscal.constants.fiscal import MODELO_FISCAL_NFE


class DocumentImportWizard(models.TransientModel):
    _inherit = "l10n_br_fiscal.document.import.wizard"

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
        # the line the document refers to, when the optional match module is
        # installed: its product and UoM are more authoritative than the
        # generic match, and it adds its own values to the line
        match_line = self._import_match_line(product.prod, product_id)
        if match_line:
            product_id = match_line.product_id
            uom_id = match_line.uom_id

        values = {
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
        values.update(self._import_match_line_values(match_line, product.prod))
        return values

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
        """Product of the purchase order line the XML references.

        The buyer already stated which product it ordered, so that product is
        authoritative even when the order is not open anymore (already
        invoiced, cancelled, still a draft): this decides the PRODUCT of the
        imported line, which is a different question from the match SOURCE -
        the line to invoice - answered by ``_import_match_line`` and requiring
        an open line. Delegating both to the candidate view made the product
        depend on the state of the order, which it must not.

        Soft dependency: ``_match_po_line`` returns nothing without
        ``purchase``, and the generic product match is used instead.
        """
        po_line = self._match_po_line(xml_product)
        return po_line.product_id if po_line else False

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
            # Same product on several XML lines? Then several wizard lines
            # share the code: consume them in order instead of keeping only
            # the last one (see the ordered consumption in the generic
            # document_import_wizard for the rationale).
            wizard_lines_by_code = defaultdict(deque)
            for wizard_line in self.imported_products_ids:
                if wizard_line.product_code:
                    wizard_lines_by_code[wizard_line.product_code].append(wizard_line)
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
                    wl = None
                    if line.product_id:
                        code_queue = wizard_lines_by_code.get(
                            line.product_id.default_code
                        )
                        if code_queue:
                            wl = code_queue.popleft()
                    if wl and wl.uom_internal:
                        line.uom_id = wl.uom_internal
                        if not wl.product_id:
                            line.product_id.uom_id = wl.uom_internal
                            line.product_id.uom_po_id = wl.uom_internal

            if self.fiscal_operation_type == "in":
                self._review_imported_piscofins(edoc)

            if not self.partner_id:
                self.partner_id = edoc.partner_id

            self._attach_original_nfe_xml_to_document(edoc)

            if self.fiscal_operation_type == "in":
                self.imported_products_ids._find_or_create_product_supplierinfo()

            return binding, edoc
        return super()._create_edoc_from_file()

    def _review_imported_piscofins(self, edoc):
        """Review the PIS/COFINS of an imported incoming NF-e: the credit
        is mapped for the purchases of a company that enables it, and the
        values that are not kept as declared are noted on the document."""
        map_piscofins = (
            edoc.company_id.nfe_import_map_piscofins
            and edoc.fiscal_operation_id.fiscal_type == "purchase"
        )
        notes = edoc.fiscal_line_ids._import_review_piscofins(
            map_piscofins=map_piscofins, company=edoc.company_id
        )
        if notes:
            edoc.message_post(
                body=Markup("<p>%s</p><ul>%s</ul>")
                % (
                    _("PIS/COFINS of the file not kept as declared:"),
                    Markup().join(Markup("<li>%s</li>") % note for note in notes),
                )
            )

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

    def _prepare_supplierinfo_vals(self):
        vals = super()._prepare_supplierinfo_vals()
        vals.update(
            {
                "partner_uom_id": self.uom_internal.id,
                "partner_uom_factor": self.uom_conversion_factor,
            }
        )
        return vals
