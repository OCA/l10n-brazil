# Copyright (C) 2013  Renato Lima - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


class DocumentLine(models.Model):
    """
    Represents a line item within a Brazilian fiscal document.

    This model defines the core structure of a fiscal document line,
    primarily linking it to its parent document (`l10n_br_fiscal.document`)
    and holding essential line-specific data like quantity and a
    descriptive name.

    The vast majority of detailed fiscal fields (e.g., product, NCM,
    CFOP, various tax bases and values) and their complex computation
    logic are inherited from `l10n_br_fiscal.document.line.mixin`.
    This delegation ensures code reusability and keeps this model
    focused on its direct relationships and core line properties.
    """

    _name = "l10n_br_fiscal.document.line"
    _inherit = "l10n_br_fiscal.document.line.mixin"
    _description = "Fiscal Document Line"

    document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document",
        string="Document",
        ondelete="cascade",
    )

    name = fields.Char(
        compute="_compute_name",
        store=True,
        precompute=True,
        readonly=False,
    )

    company_id = fields.Many2one(
        comodel_name="res.company",
        related="document_id.company_id",
        store=True,
        precompute=True,
        string="Company",
    )

    tax_framework = fields.Selection(
        related="company_id.tax_framework",
    )

    partner_id = fields.Many2one(
        comodel_name="res.partner",
        compute="_compute_partner_id",
        store=True,
        precompute=True,
        readonly=False,
    )

    # Do not depend on `document_id.partner_id`, the inverse is taking care of that
    def _compute_partner_id(self):
        for line in self:
            line.partner_id = line.document_id.partner_id

    uom_id = fields.Many2one(
        comodel_name="uom.uom",
        string="UOM",
        compute="_compute_uom_id",
        store=True,
        readonly=False,
        precompute=True,
    )

    price_unit = fields.Float(
        digits="Product Price",
        compute="_compute_price_unit_fiscal",
        store=True,
        precompute=True,
        readonly=False,
    )

    quantity = fields.Float(default=1.0)

    # Usado para tornar Somente Leitura os campos dos custos
    # de entrega quando a definição for por Total
    delivery_costs = fields.Selection(
        related="company_id.delivery_costs",
    )

    force_compute_delivery_costs_by_total = fields.Boolean(
        related="document_id.force_compute_delivery_costs_by_total"
    )

    edoc_purpose = fields.Selection(
        related="document_id.edoc_purpose",
    )

    additional_data = fields.Text()

    # Item level reference to another fiscal document (e.g. the item of the
    # original NF-e being returned). The document key comes from the
    # document related records: the line only points to one of them (needed
    # only when the document has more than one) and to the item number.
    ref_document_related_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document.related",
        string="Referenced Document",
        domain="[('document_id', '=', document_id)]",
        help="Related document of this line item. Leave empty when the "
        "document has a single related document.",
    )

    ref_document_item = fields.Integer(
        string="Referenced Item",
        help="Number of the item (nItem) in the referenced document.",
    )

    def _get_ref_document_related(self):
        """Return the related document referenced by the line: the one set
        on the line or, if the document has only one, that one."""
        self.ensure_one()
        if self.ref_document_related_id:
            return self.ref_document_related_id
        related = self.document_id.document_related_ids
        return related if len(related) == 1 else related.browse()

    @api.constrains("ref_document_related_id", "document_id")
    def _check_ref_document_related_id(self):
        """The domain of the field only applies in the interface: block a
        related document of another document (API, import)."""
        for line in self:
            related = line.ref_document_related_id
            if related and related.document_id != line.document_id:
                raise ValidationError(
                    _(
                        "%(line)s: the referenced document must be one of the "
                        "related documents of this fiscal document.",
                        line=line.name or line.product_id.display_name,
                    )
                )

    @api.depends("product_id")
    def _compute_name(self):
        for line in self:
            if line.product_id:
                line.name = line.product_id.display_name
            else:
                line.name = False

    @api.depends("product_id")
    def _compute_uom_id(self):
        for line in self:
            if line.fiscal_operation_type == "in":
                line.uom_id = line.product_id.uom_po_id
            else:
                line.uom_id = line.product_id.uom_id

    def __document_comment_vals(self):
        self.ensure_one()
        return {
            "user": self.env.user,
            "ctx": self._context,
            "doc": self.document_id if hasattr(self, "document_id") else None,
            "item": self,
        }

    def _document_comment(self):
        for line in self:
            line.additional_data = line.comment_ids.compute_message(
                line.__document_comment_vals(), line.manual_additional_data
            )

    @api.model
    def _get_imported_rate_reduction(self, rate_node):
        """Rate reduction (gRed/pRedAliq) of an imported IBS/CBS rate node."""
        red = getattr(rate_node, "gRed", None)
        return float(red.pRedAliq) if red and red.pRedAliq else 0.0

    @api.model
    def _get_imported_ibscbs_tax(self, tax_group_xmlid, percent, reduction):
        """IBS/CBS tax matching both the rate and the rate reduction of the
        XML, so that a reduced rate item (gRed) gets the reduced tax. Falls
        back to the rate alone when no tax has that reduction."""
        tax_model = self.env["l10n_br_fiscal.tax"]
        domain = [
            ("tax_group_id", "=", self.env.ref(tax_group_xmlid).id),
            ("percent_amount", "=", percent),
        ]
        return tax_model.search(
            domain + [("percent_reduction", "=", reduction)], limit=1
        ) or tax_model.search(domain, limit=1)

    @api.model
    def _add_imported_ibscbs_vals(self, ibscbs, vals):
        """Merge into ``vals`` the IBS/CBS values of an imported IBSCBS
        binding node (NFe and CTe share the same DFe schema for it).

        Returns the list of matched fiscal tax ids so each caller can
        link them into ``fiscal_tax_ids`` with its own convention (the
        NFe import framework expects raw ids, the CTe one expects
        Command tuples).
        """
        tax_ids = []
        if not (ibscbs and ibscbs.gIBSCBS):
            return tax_ids

        gibscbs = ibscbs.gIBSCBS
        base = float(gibscbs.vBC) if gibscbs.vBC else 0.0

        ibs_percent = ibs_value = ibs_reduction = 0.0
        if gibscbs.gIBSUF:
            ibs_percent = float(gibscbs.gIBSUF.pIBSUF) if gibscbs.gIBSUF.pIBSUF else 0.0
            ibs_value = float(gibscbs.gIBSUF.vIBSUF) if gibscbs.gIBSUF.vIBSUF else 0.0
            ibs_reduction = self._get_imported_rate_reduction(gibscbs.gIBSUF)
        if gibscbs.gIBSMun:
            # a single IBS tax stands for the shares of the state and of the city
            ibs_percent = round(ibs_percent + float(gibscbs.gIBSMun.pIBSMun or 0.0), 4)
            ibs_value = round(ibs_value + float(gibscbs.gIBSMun.vIBSMun or 0.0), 2)
        cbs_percent = cbs_value = cbs_reduction = 0.0
        if gibscbs.gCBS:
            cbs_percent = float(gibscbs.gCBS.pCBS) if gibscbs.gCBS.pCBS else 0.0
            cbs_value = float(gibscbs.gCBS.vCBS) if gibscbs.gCBS.vCBS else 0.0
            cbs_reduction = self._get_imported_rate_reduction(gibscbs.gCBS)

        cst_code = ibscbs.CST if ibscbs.CST else "000"
        cst_ibs = self.env.ref(
            f"l10n_br_fiscal.cst_ibs_{cst_code}", raise_if_not_found=False
        )
        if cst_ibs:
            vals["ibs_cst_id"] = cst_ibs.id
        cst_cbs = self.env.ref(
            f"l10n_br_fiscal.cst_cbs_{cst_code}", raise_if_not_found=False
        )
        if cst_cbs:
            vals["cbs_cst_id"] = cst_cbs.id

        if ibscbs.cClassTrib:
            tax_classification = self.env["l10n_br_fiscal.tax.classification"].search(
                [("code", "=", ibscbs.cClassTrib)], limit=1
            )
            if tax_classification:
                vals["tax_classification_id"] = tax_classification.id

        vals.update(
            ibs_base=base,
            ibs_percent=ibs_percent,
            ibs_value=ibs_value,
            ibs_reduction=ibs_reduction,
            cbs_base=base,
            cbs_percent=cbs_percent,
            cbs_value=cbs_value,
            cbs_reduction=cbs_reduction,
        )

        ibs_tax = self._get_imported_ibscbs_tax(
            "l10n_br_fiscal.tax_group_ibs", ibs_percent, ibs_reduction
        )
        if ibs_tax:
            vals["ibs_tax_id"] = ibs_tax.id
            tax_ids.append(ibs_tax.id)
        cbs_tax = self._get_imported_ibscbs_tax(
            "l10n_br_fiscal.tax_group_cbs", cbs_percent, cbs_reduction
        )
        if cbs_tax:
            vals["cbs_tax_id"] = cbs_tax.id
            tax_ids.append(cbs_tax.id)
        return tax_ids
