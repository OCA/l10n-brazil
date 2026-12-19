# Copyright (C) 2013  Renato Lima - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from lxml import etree

from odoo import api, fields, models

from ..constants.fiscal import (
    FISCAL_IN,
    PIS_COFINS_CST_ENTRY_WITHOUT_CREDIT,
    SITUACAO_EDOC_EM_DIGITACAO,
    TAX_DOMAIN_COFINS,
    TAX_DOMAIN_IPI,
    TAX_DOMAIN_PIS,
    TAX_FRAMEWORK_SIMPLES_ALL,
)

ENTRY_CST_FIELD_NAMES = ("entry_ipi_cst_id", "entry_pis_cst_id", "entry_cofins_cst_id")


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

    entry_ipi_cst_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cst",
        string="IPI CST of the Entry (company)",
        domain="[('tax_domain', '=', 'ipi'), ('cst_type', 'in', ('in', 'all'))]",
        compute="_compute_entry_cst_ids",
        store=True,
        readonly=False,
        copy=False,
        help="IPI CST the company books for this entry, from the fiscal operation "
        "of the entry. The CST in the imported file is the one of the supplier "
        "(an outgoing operation) and stays as it came.",
    )

    entry_pis_cst_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cst",
        string="PIS CST of the Entry (company)",
        domain="[('tax_domain', '=', 'pis'), ('cst_type', 'in', ('in', 'all'))]",
        compute="_compute_entry_cst_ids",
        store=True,
        readonly=False,
        copy=False,
        help="PIS CST the company books for this entry: the credit CST of the "
        "operation in the non-cumulative regime, 70 (acquisition without credit "
        "right) in the cumulative one.",
    )

    entry_cofins_cst_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cst",
        string="COFINS CST of the Entry (company)",
        domain="[('tax_domain', '=', 'cofins'), ('cst_type', 'in', ('in', 'all'))]",
        compute="_compute_entry_cst_ids",
        store=True,
        readonly=False,
        copy=False,
        help="COFINS CST the company books for this entry: the credit CST of the "
        "operation in the non-cumulative regime, 70 (acquisition without credit "
        "right) in the cumulative one.",
    )

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == "form":
            arch = self._add_entry_cst_fields(arch)
        return arch, view

    @api.model
    def _add_entry_cst_fields(self, arch):
        """Entry CSTs right after the CST of the file on the tax pages. They
        exist only on this model, not on the shared fiscal form template."""
        for tax in ("ipi", "pis", "cofins"):
            anchors = arch.xpath(f".//page[@name='{tax}']//field[@name='{tax}_cst_id']")
            name = f"entry_{tax}_cst_id"
            if not anchors or arch.xpath(f".//field[@name='{name}']"):
                continue
            field = etree.Element(
                "field",
                name=name,
                readonly="1",
                invisible=f"not {name}",
                options="{'no_create': True, 'no_open': True}",
            )
            anchors[0].addnext(field)
        return arch

    @api.depends(
        "fiscal_operation_line_id",
        "product_id",
        "partner_id",
        "ncm_id",
        "company_id.profit_calculation",
        "company_id.piscofins_id",
        "cfop_id",
        "document_id.imported_document",
    )
    def _compute_entry_cst_ids(self):
        """A line of a document that is no longer being typed keeps the entry
        CST it has: a change of the company regime must not rewrite the books
        of a confirmed entry. Only the typing phase follows the regime, and
        the action menu recalculates it on demand."""
        for line in self:
            if line._entry_cst_is_frozen():
                line.entry_ipi_cst_id = line.entry_ipi_cst_id
                line.entry_pis_cst_id = line.entry_pis_cst_id
                line.entry_cofins_cst_id = line.entry_cofins_cst_id
                continue
            values = line._get_entry_cst_values()
            line.entry_ipi_cst_id = values["entry_ipi_cst_id"]
            line.entry_pis_cst_id = values["entry_pis_cst_id"]
            line.entry_cofins_cst_id = values["entry_cofins_cst_id"]

    def _get_entry_cst_values(self):
        self.ensure_one()
        ipi = pis = cofins = self.env["l10n_br_fiscal.cst"]
        if (
            self._is_imported()
            and self.fiscal_operation_type == FISCAL_IN
            and self.fiscal_operation_line_id
        ):
            taxes = self._map_fiscal_taxes_of_line()["taxes"]
            ipi = taxes.get(TAX_DOMAIN_IPI, ipi).cst_in_id
            pis = self._get_entry_piscofins_cst(
                TAX_DOMAIN_PIS, taxes.get(TAX_DOMAIN_PIS)
            )
            cofins = self._get_entry_piscofins_cst(
                TAX_DOMAIN_COFINS, taxes.get(TAX_DOMAIN_COFINS)
            )
        return {
            "entry_ipi_cst_id": ipi.id,
            "entry_pis_cst_id": pis.id,
            "entry_cofins_cst_id": cofins.id,
        }

    @api.model_create_multi
    def create(self, vals_list):
        """The entry CST of an imported line is set at its creation, not left
        to the lazy compute: that one keeps what a frozen line has, which is
        nothing yet when the document is confirmed in the same transaction
        that creates the line (or was already created confirmed)."""
        lines = super().create(vals_list)
        for line, vals in zip(lines, vals_list, strict=True):
            if line._is_imported() and not any(
                name in vals
                for name in (
                    "entry_ipi_cst_id",
                    "entry_pis_cst_id",
                    "entry_cofins_cst_id",
                )
            ):
                line.write(line._get_entry_cst_values())
        return lines

    def _entry_cst_is_frozen(self):
        """True when the document of the line is past the typing phase."""
        self.ensure_one()
        document = self.document_id
        return bool(document) and document.state_edoc != SITUACAO_EDOC_EM_DIGITACAO

    def _get_entry_piscofins_cst(self, tax_domain, tax):
        """Non-cumulative regime: the credit CST of the mapped tax, or 70 when
        the gates forbid the credit (use and consumption, fixed asset) and the
        company books its entries by the creditability map, as its ledger
        does. Cumulative regime (presumed or arbitrated profit, or a Lucro
        Real company that stays cumulative): 70. Simples Nacional keeps the
        mapped CST.

        It reads the gates, never the creditability map: the map reads this
        CST on an imported entry."""
        self.ensure_one()
        company = self.company_id
        cst = tax.cst_in_id if tax else self.env["l10n_br_fiscal.cst"]
        if company.tax_framework in TAX_FRAMEWORK_SIMPLES_ALL:
            return cst
        if not self._is_non_cumulative() or (
            cst.default_creditable_tax
            and company._books_entry_by_creditability()
            and self.cfop_id.type_in_out == FISCAL_IN
            and not self._tax_credit_gates_allow(tax_domain)
        ):
            return self.env.ref(f"l10n_br_fiscal.cst_{tax_domain}_70")
        return cst

    def _get_creditability_cst(self, tax_domain):
        """An imported entry carries the CST of the supplier, which is an
        outgoing one: the credit is decided by the CST the company books."""
        entry_field = f"entry_{tax_domain}_cst_id"
        if entry_field in self._fields and self._is_imported():
            entry_cst = self[entry_field]
            if entry_cst:
                return entry_cst
        return super()._get_creditability_cst(tax_domain)

    def _entry_piscofins_without_credit(self, tax_domain):
        """True when the entry books PIS or COFINS without credit right (CST 70
        to 75)."""
        self.ensure_one()
        cst = self[f"entry_{tax_domain}_cst_id"]
        return cst.code in PIS_COFINS_CST_ENTRY_WITHOUT_CREDIT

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
