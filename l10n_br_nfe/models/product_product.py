# Copyright 2020 Akretion (Raphaël Valyi <raphael.valyi@akretion.com>)
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import api, models
from odoo.fields import Domain


class ProductProduct(models.Model):
    _inherit = "product.product"
    _nfe40_odoo_module = "odoo.addons.l10n_br_nfe_spec.models.v4_0.leiaute_nfe_v4_00"
    _nfe_search_keys = ["default_code", "barcode"]

    def match_or_create_m2o(self, rec_dict, parent_dict, model=None):
        domain_name, domain_barcode, domain_default_code = [], [], []

        if parent_dict.get("nfe40_xProd") and parent_dict.get("nfe40_cProd"):
            supplier_id = self.env["product.supplierinfo"].search(
                [
                    ("product_code", "=", parent_dict["nfe40_cProd"]),
                    ("product_name", "=", parent_dict["nfe40_xProd"]),
                ],
                limit=1,
            )
            if supplier_id and supplier_id.product_id:
                return supplier_id.product_id.id
        if parent_dict.get("nfe40_xProd"):
            rec_dict["name"] = parent_dict["nfe40_xProd"]
            domain_name = [("name", "=", rec_dict.get("name"))]

        if (
            parent_dict.get("nfe40_cEANTrib")
            and parent_dict["nfe40_cEANTrib"] != "SEM GTIN"
        ):
            rec_dict["barcode"] = parent_dict["nfe40_cEANTrib"]
        # The product is created with the barcode of the taxable unit (cEANTrib),
        # but the one of the commercial unit (cEAN) identifies it as well: a
        # product registered with the barcode of the box is found by a note that
        # sells boxes and taxes units.
        barcodes = [
            parent_dict[tag]
            for tag in ("nfe40_cEANTrib", "nfe40_cEAN")
            if parent_dict.get(tag) and parent_dict[tag] != "SEM GTIN"
        ]
        if barcodes:
            domain_barcode = [("barcode", "in", barcodes)]

        if parent_dict.get("nfe40_cProd"):
            rec_dict["default_code"] = parent_dict["nfe40_cProd"]
            domain_default_code = [("default_code", "=", rec_dict.get("default_code"))]

        informed_domains = [
            domain
            for domain in (domain_name, domain_barcode, domain_default_code)
            if domain
        ]
        if informed_domains:
            match = self.search(Domain.OR(informed_domains), limit=1)
            if match:
                return match.id

        if not self.env["spec.mixin"]._spec_import_can_create(self):
            return self.env["spec.mixin"]._spec_import_forbidden(self, rec_dict)

        # the import wizard tells the fiscal type of the products it creates,
        # from the operation line chosen for each item: the XML only carries
        # the issuer side of the operation
        fiscal_type = self.env.context.get("import_product_fiscal_types", {}).get(
            parent_dict.get("nfe40_cProd")
        )
        if fiscal_type:
            rec_dict["fiscal_type"] = fiscal_type

        if self.env.context.get("dry_run"):
            rec_id = self.new(rec_dict).id
        else:
            rec_id = self.with_context(parent_dict=parent_dict).create(rec_dict).id
        return rec_id

    @api.model
    def default_get(self, default_fields):
        """
        The nfe.40.prod mixin (prod XML tag) cannot be injected in
        the product.product object because the tag includes attributes from the
        Odoo fiscal document line and because we may have an Nfe with
        lines decsriptions instead of full blown products.
        So a part of the mapping is done
        in the fiscal document line:
        from Odoo -> XML by using related fields/_compute
        from XML -> Odoo by overriding the product default_get method
        """
        values = super().default_get(default_fields)
        parent_dict = self.env.context.get("parent_dict", {})
        if parent_dict.get("nfe40_xProd"):
            values["name"] = parent_dict["nfe40_xProd"]

        # Price Unit
        if parent_dict.get("nfe40_vUnCom"):
            values["standard_price"] = parent_dict.get("nfe40_vUnCom")
            values["list_price"] = parent_dict.get("nfe40_vUnCom")

        # Barcode
        if (
            parent_dict.get("nfe40_cEANTrib")
            and parent_dict["nfe40_cEANTrib"] != "SEM GTIN"
        ):
            values["barcode"] = parent_dict["nfe40_cEANTrib"]

        # NCM
        if parent_dict.get("nfe40_NCM"):
            ncm = self.env["l10n_br_fiscal.ncm"].search(
                [("code_unmasked", "=", parent_dict["nfe40_NCM"])], limit=1
            )

            values["ncm_id"] = ncm.id

            if not ncm:  # FIXME should not happen with prod data
                ncm = (
                    self.env["l10n_br_fiscal.ncm"]
                    .sudo()
                    .create(
                        {
                            "name": parent_dict["nfe40_NCM"],
                            "code": parent_dict["nfe40_NCM"],
                        }
                    )
                )
                values["ncm_id"] = ncm.id
        return values
