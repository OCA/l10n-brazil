# Copyright (C) 2019  Renato Lima - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..constants.fiscal import (
    CFOP_DESTINATION_EXPORT,
    FINAL_CUSTOMER,
    FISCAL_COMMENT_LINE,
    FISCAL_IN,
    FISCAL_OUT,
    NFE_IND_IE_DEST,
    NFE_IND_IE_DEST_9,
    OPERATION_STATE,
    OPERATION_STATE_DEFAULT,
    PRODUCT_FISCAL_TYPE,
    TAX_DOMAIN_CBS,
    TAX_DOMAIN_IBS,
    TAX_DOMAIN_ICMS,
    TAX_DOMAIN_ICMS_SN,
    TAX_DOMAIN_II,
    TAX_DOMAIN_IPI,
    TAX_DOMAIN_ISSQN,
    TAX_FRAMEWORK,
    TAX_FRAMEWORK_NORMAL,
    TAX_ICMS_OR_ISSQN,
)
from ..constants.icms import ICMS_ORIGIN, ICMS_SN_TAX_WITHOUT_CREDIT


class OperationLine(models.Model):
    _name = "l10n_br_fiscal.operation.line"
    _description = "Fiscal Operation Line"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "sequence, id"

    sequence = fields.Integer(
        default=10,
        help="Among the lines that match a document line with the same number "
        "of criteria, the one with the lowest sequence is used.",
    )

    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        string="Operation",
        ondelete="cascade",
        required=True,
    )

    name = fields.Char(required=True)

    document_type_id = fields.Many2one(comodel_name="l10n_br_fiscal.document.type")

    require_product_on_tax_definition = fields.Boolean(
        string="Require Product on Tax Definition",
        help=(
            "When enabled, every wildcard Tax Definition (without NCM, CEST, "
            "NBM, City/National Taxation Code, or Service Type restrictions) "
            "linked to this Operation Line must have at least one Product "
            "before the line can be approved. This validation runs only when "
            "the line is set to approved state; changes to Tax Definitions "
            "after approval are not verified."
        ),
    )

    tax_classification_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax.classification",
        string="Tax Classification",
    )

    cfop_internal_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cfop",
        string="CFOP Internal",
        domain="[('type_in_out', '=', fiscal_operation_type), "
        "('destination', '=', '1'),"
        "('type_move', '=ilike', fiscal_type + '%')]",
    )

    cfop_external_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cfop",
        string="CFOP External",
        domain="[('type_in_out', '=', fiscal_operation_type), "
        "('type_move', '=ilike', fiscal_type + '%'), "
        "('destination', '=', '2')]",
    )

    cfop_export_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cfop",
        string="CFOP Export",
        domain="[('type_in_out', '=', fiscal_operation_type), "
        "('type_move', '=ilike', fiscal_type + '%'), "
        "('destination', '=', '3')]",
    )

    is_icmsst = fields.Boolean(
        string="ICMS ST?",
        compute="_compute_is_icmsst",
        store=True,
        help="Indicates that this Operation Line is meant to be used for "
        "products/operations subject to ICMS Tax Substitution "
        "(Substituição Tributária), based on the CFOPs assigned to it. "
        "Used to automatically select the right Operation Line when a "
        "Fiscal Operation has separate lines for regular and ICMS ST "
        "scenarios.",
    )

    fiscal_operation_type = fields.Selection(
        related="fiscal_operation_id.fiscal_operation_type",
        string="Fiscal Operation Type",
        store=True,
    )

    fiscal_type = fields.Selection(
        related="fiscal_operation_id.fiscal_type",
        string="Fiscal Type",
        store=True,
    )

    tax_icms_or_issqn = fields.Selection(
        selection=TAX_ICMS_OR_ISSQN,
        string="ICMS or ISSQN Tax",
    )

    line_inverse_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation.line",
        string="Operation Line Inverse",
        domain="[('fiscal_operation_type', '!=', fiscal_operation_type)]",
        copy=False,
    )

    line_refund_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation.line",
        string="Operation Line Refund",
        domain="[('fiscal_operation_type', '!=', fiscal_operation_type)]",
        copy=False,
    )

    partner_tax_framework = fields.Selection(selection=TAX_FRAMEWORK)

    ind_ie_dest = fields.Selection(
        selection=NFE_IND_IE_DEST,
        string="ICMS Taxpayer",
    )

    ind_final = fields.Selection(
        selection=FINAL_CUSTOMER,
        string="Final Consumption Operation",
        help="Restricts this operation line to documents whose final consumer "
        "indicator matches the selected value. When empty the line applies to "
        "any operation.",
    )

    product_types = fields.Char(
        string="Product Fiscal Types",
        help="Comma-separated codes of the product fiscal types this line "
        "applies to, e.g. 00,04. When empty the line applies to any type.",
    )

    company_tax_framework = fields.Selection(selection=TAX_FRAMEWORK)

    add_to_amount = fields.Boolean(string="Add to Document Amount?", default=True)

    icms_origins = fields.Char(
        string="Origins",
        help="Comma-separated codes of the product origins this line applies "
        "to, e.g. 1,2,3,8. When empty the line applies to any origin.",
    )

    tax_definition_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.tax.definition",
        inverse_name="fiscal_operation_line_id",
        string="Tax Definition",
        copy=True,
    )

    # Behavior for additional values and costs
    additional_values_definition = fields.Selection(
        selection=[
            ("tax", "Defined In Tax (Default)"),
            ("add", "Include"),
            ("do_not_add", "Do not Include"),
        ],
        default="tax",
        required=True,
        string="Include other values in tax base",
        help="Defined In Tax: use the setting of each tax group. Include or Do not "
        "Include: override it for every tax of the line (freight, insurance and "
        "other costs added to or removed from the base).",
    )

    comment_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.comment",
        domain=[("object", "=", FISCAL_COMMENT_LINE)],
        string="Comment",
    )

    state = fields.Selection(
        selection=OPERATION_STATE,
        default=OPERATION_STATE_DEFAULT,
        index=True,
        readonly=True,
        tracking=True,
        copy=False,
    )

    date_start = fields.Datetime(string="Start Date")

    date_end = fields.Datetime(string="End Date")

    _sql_constraints = [
        (
            "fiscal_operation_name_uniq",
            "unique (name, fiscal_operation_id)",
            "Fiscal Operation Line already exists with this name!",
        )
    ]

    @api.depends(
        "cfop_internal_id.is_icmsst",
        "cfop_external_id.is_icmsst",
        "cfop_export_id.is_icmsst",
    )
    def _compute_is_icmsst(self):
        for line in self:
            line.is_icmsst = bool(
                line.cfop_internal_id.is_icmsst
                or line.cfop_external_id.is_icmsst
                or line.cfop_export_id.is_icmsst
            )

    def get_document_type(self, company):
        self.ensure_one()
        if self.document_type_id:
            document_type = self.document_type_id
        else:
            if not company.document_type_id:
                raise UserError(
                    self.env._(
                        "You need to set a default fiscal document in your company!"
                    )
                )

            document_type = company.document_type_id

        return document_type

    def _get_cfop(self, company, partner):
        cfop = self.env["l10n_br_fiscal.cfop"]
        if partner.state_id == company.state_id:
            cfop = self.cfop_internal_id
        if partner.state_id != company.state_id:
            cfop = self.cfop_external_id
        if partner.country_id != company.country_id:
            cfop = self.cfop_export_id
        return cfop

    def _get_tax_classification(self, company, cfop=None):
        if cfop and cfop.tax_classification_id:
            return cfop.tax_classification_id
        if self.tax_classification_id:
            return self.tax_classification_id
        elif company.tax_classification_id:
            return company.tax_classification_id
        return self.env["l10n_br_fiscal.tax.classification"]

    def _build_mapping_result_ipi(self, mapping_result, tax_definition):
        if tax_definition and tax_definition.ipi_guideline_id:
            mapping_result["ipi_guideline"] = tax_definition.ipi_guideline_id

    def _build_mapping_result_icms(self, mapping_result, tax_definition):
        if tax_definition and tax_definition.is_benefit:
            mapping_result["icms_tax_benefit_id"] = tax_definition.id

    def _map_icmssn_tax_without_credit(self, mapping_result, partner):
        """A non-contributor of the ICMS cannot take the ICMS credit granted
        by a company of the Simples Nacional, which is for goods bought to be
        resold or industrialized (LC 123/2006, art. 23, § 1º), so on a sale
        to it the tax with credit (CSOSN 101 and 201) gives way to the one
        without (CSOSN 102 and 202)."""
        tax = mapping_result["taxes"].get(TAX_DOMAIN_ICMS_SN)
        if (
            not tax
            or self.fiscal_operation_type != FISCAL_OUT
            or partner.ind_ie_dest != NFE_IND_IE_DEST_9
        ):
            return
        cst = tax.cst_from_tax(self.fiscal_operation_type)
        xmlid = ICMS_SN_TAX_WITHOUT_CREDIT.get(cst.code)
        if xmlid:
            mapping_result["taxes"][TAX_DOMAIN_ICMS_SN] = self.env.ref(xmlid)

    def _build_mapping_result(self, mapping_result, tax_definition):
        mapping_result["taxes"][tax_definition.tax_domain] = tax_definition.tax_id
        self._build_mapping_result_icms(
            mapping_result,
            tax_definition.filtered(lambda t: t.tax_domain == TAX_DOMAIN_ICMS),
        )
        self._build_mapping_result_ipi(
            mapping_result,
            tax_definition.filtered(lambda t: t.tax_domain == TAX_DOMAIN_IPI),
        )

    def _build_mapping_result_piscofins(self, mapping_result, company, ncm):
        # NCMs with several PIS/COFINS rates need explicit configuration,
        # so the company regime is only a fallback for NCMs without any.
        if len(ncm.piscofins_ids) == 1:
            piscofins = ncm.piscofins_ids
            for tax in piscofins.tax_pis_id | piscofins.tax_cofins_id:
                mapping_result["taxes"][tax.tax_domain] = tax
        elif not ncm.piscofins_ids:
            piscofins = company.piscofins_id
            for tax in piscofins.tax_pis_id | piscofins.tax_cofins_id:
                mapping_result["taxes"].setdefault(tax.tax_domain, tax)

    def map_fiscal_taxes(
        self,
        company,
        partner,
        product=None,
        fiscal_price=None,
        fiscal_quantity=None,
        ncm=None,
        nbm=None,
        nbs=None,
        cest=None,
        city_taxation_code=None,
        national_taxation_code=None,
        service_type=None,
        ind_final=None,
        tax_classification=None,
        reference_date=None,
    ):
        """
        Map and determine the applicable fiscal taxes, CFOP, IPI guideline,
        and ICMS tax benefit for a given context.

        The method aggregates tax definitions from various sources, applying a
        precedence order:
        1. Company-level tax definitions.
        2. NCM-defined taxes (IPI, II).
        3. ICMS Regulation specific taxes.
        4. Taxes defined directly on this fiscal operation line.
        5. Taxes defined on the determined CFOP.
        6. Taxes from the partner's fiscal profile.

        It also filters taxes based on whether the product is subject to
        ICMS or ISSQN.

        :param company: The company record (res.company).
        :param partner: The partner record (res.partner).
        :param product: Optional product record (product.product).
        :param fiscal_price: (Unused in direct logic; kept for signature
            consistency for overrides/extensions)
        :param fiscal_quantity: (Unused in direct logic; kept for signature
            consistency for overrides/extensions)
        :param ncm: Optional NCM record (l10n_br_fiscal.ncm);
            defaults to product's NCM.
        :param nbm: Optional NBM record (l10n_br_fiscal.nbm);
            defaults to product's NBM.
        :param nbs: Optional NBS record (l10n_br_fiscal.nbs);
            defaults to product's NBS.
        :param cest: Optional CEST record (l10n_br_fiscal.cest);
            defaults to product's CEST.
        :param city_taxation_code: Optional City Taxation Code record
            (l10n_br_fiscal.city.taxation.code).
        :param national_taxation_code: Optional National Taxation Code record
            (l10n_br_fiscal.national.taxation.code).
        :param service_type: Optional Service Type record
            (l10n_br_fiscal.service.type).
        :param ind_final: (Passed to icms_regulation_id.map_tax; not directly
            used for tax calculation here)
        :param tax_classification: Optional Tax Classification record
            (l10n_br_fiscal.tax.classification) chosen on the document line;
            defaults to the one of the operation line or of the company.
        :param reference_date: Optional datetime used to check the validity
            of tax definitions; defaults to now.
        :return: A dictionary containing:
            - 'taxes': A dictionary of applicable tax records
              (l10n_br_fiscal.tax) keyed by their tax_domain.
            - 'cfop': The determined CFOP record (l10n_br_fiscal.cfop).
            - 'ipi_guideline': The determined IPI guideline record
              (l10n_br_fiscal.tax.ipi.guideline).
            - 'icms_tax_benefit_id': The determined ICMS tax benefit record
              ID (l10n_br_fiscal.tax.definition) or False.
            - 'tax_classification': The determined Tax Classification record
              (l10n_br_fiscal.tax.classification).
        """
        mapping_result = {
            "taxes": {},
            "cfop": False,
            "ipi_guideline": self.env.ref("l10n_br_fiscal.tax_guideline_999"),
            "icms_tax_benefit_id": False,
            "tax_classification": False,
        }

        self.ensure_one()

        # Define CFOP
        mapping_result["cfop"] = self._get_cfop(company, partner)

        # Define Tax Classification
        mapping_result["tax_classification"] = (
            tax_classification
            or self._get_tax_classification(company, mapping_result["cfop"])
        )

        # 1 Get Tax Defs from Company
        for tax_definition in company.tax_definition_ids.map_tax_definition(
            company,
            partner,
            product,
            ncm=ncm,
            nbm=nbm,
            nbs=nbs,
            cest=cest,
            city_taxation_code=city_taxation_code,
            national_taxation_code=national_taxation_code,
            service_type=service_type,
            cfop=mapping_result["cfop"],
            reference_date=reference_date,
        ):
            self._build_mapping_result(mapping_result, tax_definition)

        # 1_5 From Tax Classification
        if mapping_result["tax_classification"]:
            mapping_result["taxes"][TAX_DOMAIN_CBS] = mapping_result[
                "tax_classification"
            ].tax_cbs_id

            mapping_result["taxes"][TAX_DOMAIN_IBS] = mapping_result[
                "tax_classification"
            ].tax_ibs_id

        # 1_6 Simples Nacional: no ICMS credit to a non-contributor. The tax
        # definitions below, set on purpose, still prevail.
        self._map_icmssn_tax_without_credit(mapping_result, partner)

        # 2 From NCM
        if not ncm and product:
            ncm = product.ncm_id

        if company.tax_framework == TAX_FRAMEWORK_NORMAL:
            tax_ipi = ncm.tax_ipi_id
            tax_ii = ncm.tax_ii_id
            mapping_result["taxes"][TAX_DOMAIN_IPI] = tax_ipi

            self._build_mapping_result_piscofins(mapping_result, company, ncm)

            if (
                mapping_result["cfop"].destination == CFOP_DESTINATION_EXPORT
                and mapping_result["cfop"].type_in_out == FISCAL_IN
            ):
                mapping_result["taxes"][TAX_DOMAIN_II] = tax_ii

            # 3 From ICMS Regulation
            if company.icms_regulation_id:
                icms_taxes, icms_tax_defs = company.icms_regulation_id.map_tax(
                    company=company,
                    partner=partner,
                    product=product,
                    ncm=ncm,
                    nbm=nbm,
                    cest=cest,
                    operation_line=self,
                    ind_final=ind_final,
                    reference_date=reference_date,
                )

                for tax_def in icms_tax_defs:
                    self._build_mapping_result_icms(mapping_result, tax_def)

                for tax in icms_taxes:
                    mapping_result["taxes"][tax.tax_domain] = tax

        # 4 From Operation Line
        for tax_definition in self.tax_definition_ids.map_tax_definition(
            company,
            partner,
            product,
            ncm=ncm,
            nbm=nbm,
            nbs=nbs,
            cest=cest,
            city_taxation_code=city_taxation_code,
            national_taxation_code=national_taxation_code,
            service_type=service_type,
            cfop=mapping_result["cfop"],
            reference_date=reference_date,
        ):
            self._build_mapping_result(mapping_result, tax_definition)

        # 5 From CFOP
        for tax_definition in mapping_result[
            "cfop"
        ].tax_definition_ids.map_tax_definition(
            company,
            partner,
            product,
            ncm=ncm,
            nbm=nbm,
            nbs=nbs,
            cest=cest,
            city_taxation_code=city_taxation_code,
            national_taxation_code=national_taxation_code,
            service_type=service_type,
            cfop=mapping_result["cfop"],
            reference_date=reference_date,
        ):
            self._build_mapping_result(mapping_result, tax_definition)

        # 6 From Partner Profile
        for (
            tax_definition
        ) in partner.fiscal_profile_id.tax_definition_ids.map_tax_definition(
            company,
            partner,
            product,
            ncm=ncm,
            nbm=nbm,
            nbs=nbs,
            cest=cest,
            city_taxation_code=city_taxation_code,
            national_taxation_code=national_taxation_code,
            service_type=service_type,
            cfop=mapping_result["cfop"],
            reference_date=reference_date,
        ):
            self._build_mapping_result(mapping_result, tax_definition)

        if product.tax_icms_or_issqn == TAX_DOMAIN_ICMS:
            mapping_result["taxes"].pop(TAX_DOMAIN_ISSQN, None)
        elif product.tax_icms_or_issqn == TAX_DOMAIN_ISSQN:
            mapping_result["taxes"].pop(TAX_DOMAIN_ICMS, None)
        else:
            mapping_result["taxes"].pop(TAX_DOMAIN_ICMS, None)
            mapping_result["taxes"].pop(TAX_DOMAIN_ISSQN, None)

        return mapping_result

    def action_review(self):
        self.write({"state": "review"})

    @api.constrains("product_types", "icms_origins")
    def _check_code_lists(self):
        for field, selection in (
            ("product_types", PRODUCT_FISCAL_TYPE),
            ("icms_origins", ICMS_ORIGIN),
        ):
            valid = {code for code, _label in selection}
            for line in self.filtered(field):
                invalid = {code.strip() for code in line[field].split(",")} - valid
                if invalid:
                    raise ValidationError(
                        self.env._(
                            "Invalid codes in %(field)s: %(codes)s",
                            field=self._fields[field].string,
                            codes=", ".join(sorted(invalid)),
                        )
                    )

    @api.constrains("state", "tax_definition_ids", "require_product_on_tax_definition")
    def _check_tax_definition_products(self):
        for line in self.filtered(
            lambda line: line.state == "approved"
            and line.require_product_on_tax_definition
        ):
            wildcard_tax_defs = line.tax_definition_ids.filtered(
                lambda tax_def: not (
                    tax_def.ncm_ids
                    or tax_def.cest_ids
                    or tax_def.nbm_ids
                    or tax_def.city_taxation_code_ids
                    or tax_def.national_taxation_code_ids
                    or tax_def.service_type_ids
                )
            )
            empty_wildcard_tax_defs = wildcard_tax_defs.filtered(
                lambda tax_def: not tax_def.product_ids
            )
            if empty_wildcard_tax_defs:
                raise ValidationError(
                    self.env._(
                        "Operation Line %(line)s: Wildcard Tax Definitions "
                        "(without NCM, CEST, NBM, or Taxation Code "
                        "restrictions) must have at least one Product. "
                        "Missing on: %(tax_definitions)s",
                        line=line.name,
                        tax_definitions=", ".join(
                            empty_wildcard_tax_defs.mapped("display_name")
                        ),
                    )
                )

    def unlink(self):
        lines = self.filtered(lambda line: line.state == "approved")
        if lines:
            raise UserError(
                self.env._("You cannot delete an Operation Line which is not draft !")
            )
        return super().unlink()

    @api.onchange("fiscal_operation_id")
    def _onchange_fiscal_operation_id(self):
        if not self.fiscal_operation_id.fiscal_operation_type:
            warning = {
                "title": self.env._("Warning!"),
                "message": self.env._("You must first select a operation type."),
            }
            return {"warning": warning}
