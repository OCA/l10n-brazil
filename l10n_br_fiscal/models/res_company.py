# Copyright (C) 2013  Renato Lima - Akretion
# Copyright (C) 2020  Luis Felipe Mileo - KMEE
# Copyright (C) 2023  Antônio S. Pereira Neto - Engenere
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import logging

from odoo import api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

from ..constants.fiscal import (
    CFOP_INDUSTRIALIZATION_FOR_THIRD_PARTY,
    COEFFICIENT_R,
    INDUSTRY_TYPE,
    INDUSTRY_TYPE_TRANSFORMATION,
    PROCESSADOR,
    PROCESSADOR_NENHUM,
    PROFIT_CALCULATION,
    PROFIT_CALCULATION_PRESUMED,
    SIMPLES_IBS_CBS_REGIME,
    SIMPLES_IBS_CBS_REGIME_UNIFIED,
    SIMPLIFIED_TAX_ANNEX_COMMERCE,
    SIMPLIFIED_TAX_ANNEX_INDUSTRY,
    TAX_DOMAIN_CBS,
    TAX_DOMAIN_COFINS,
    TAX_DOMAIN_COFINS_WH,
    TAX_DOMAIN_CSLL,
    TAX_DOMAIN_CSLL_WH,
    TAX_DOMAIN_IBS,
    TAX_DOMAIN_ICMS,
    TAX_DOMAIN_ICMS_SN,
    TAX_DOMAIN_INSS,
    TAX_DOMAIN_INSS_WH,
    TAX_DOMAIN_IPI,
    TAX_DOMAIN_IRPJ,
    TAX_DOMAIN_IRPJ_WH,
    TAX_DOMAIN_ISSQN,
    TAX_DOMAIN_ISSQN_WH,
    TAX_DOMAIN_PIS,
    TAX_DOMAIN_PIS_WH,
    TAX_FRAMEWORK,
    TAX_FRAMEWORK_NORMAL,
    TAX_FRAMEWORK_SIMPLES,
    TAX_FRAMEWORK_SIMPLES_ALL,
)

_logger = logging.getLogger(__name__)


class ResCompany(models.Model):
    _inherit = "res.company"

    simplified_tax_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.simplified.tax",
        string="Effective Taxes",
        help="Simples Nacional effective tax rate for each annex, "
        "based on the range the company currently falls into.",
        compute="_compute_simplified_tax_ids",
    )

    def _get_company_address_field_names(self):
        partner_fields = super()._get_company_address_field_names()
        return partner_fields + [
            "legal_nature_id",
            "cnae_main_id",
        ]

    def _inverse_legal_nature_id(self):
        """Write the l10n_br specific functional fields."""
        for c in self:
            c.partner_id.legal_nature_id = c.legal_nature_id

    def _inverse_cnae_main_id(self):
        """Write the l10n_br specific functional fields."""
        for c in self:
            c.partner_id.cnae_main_id = c.cnae_main_id

    @api.depends("partner_id", "partner_id.tax_framework")
    def _compute_tax_framework(self):
        for c in self:
            c.tax_framework = c.partner_id.tax_framework

    def _inverse_tax_framework(self):
        """Write the l10n_br specific functional fields."""
        for c in self:
            c.partner_id.tax_framework = c.tax_framework

    legal_nature_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.legal.nature",
        string="Legal Nature",
        compute="_compute_address",
        inverse="_inverse_legal_nature_id",
    )

    cnae_main_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cnae",
        compute="_compute_address",
        inverse="_inverse_cnae_main_id",
        domain="[('internal_type', '=', 'normal'), "
        "('id', 'not in', cnae_secondary_ids)]",
        string="Main CNAE",
    )

    cnae_secondary_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.cnae",
        domain="[('internal_type', '=', 'normal'), ('id', '!=', cnae_main_id)]",
        string="Secondary CNAE",
    )

    tax_framework = fields.Selection(
        selection=TAX_FRAMEWORK,
        default=TAX_FRAMEWORK_NORMAL,
        compute="_compute_tax_framework",
        inverse="_inverse_tax_framework",
        store=True,
    )

    profit_calculation = fields.Selection(
        selection=PROFIT_CALCULATION,
        default=PROFIT_CALCULATION_PRESUMED,
    )

    is_industry = fields.Boolean(
        help="If your company is industry or ......",
        default=False,
    )

    industry_type = fields.Selection(
        selection=INDUSTRY_TYPE,
        default=INDUSTRY_TYPE_TRANSFORMATION,
    )

    annual_revenue = fields.Monetary(
        currency_field="currency_id",
        help="Gross revenue accumulated over the 12 months before the current "
        "assessment period (RBT12). Under the Simples Nacional it sets the range "
        "of each annex, hence the effective tax rates and the ICMS credit rate "
        "stated on the invoices, which is the one of the range the company was "
        "in the month before the operation (LC 123/2006, art. 18 and art. 23).",
    )

    payroll_amount = fields.Monetary(
        string="Last Period Payroll Amount",
        currency_field="currency_id",
    )

    simplified_tax_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.simplified.tax",
        string="Main Activity Annex",
        help="Annex of the Simples Nacional of the main activity of the company, "
        "found from its main CNAE and, for the services the R factor moves "
        "between the Annex III and the Annex V, from its R factor. It applies to "
        "the operations whose CFOP does not tell their annex, such as services.",
        compute="_compute_simplified_tax",
        store=True,
        readonly=True,
    )

    simplified_tax_range_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.simplified.tax.range",
        string="Main Activity Range",
        help="Range of the annex of the main activity the company currently "
        "falls into, given its gross revenue of the last 12 months.",
        compute="_compute_simplified_tax",
        store=True,
        readonly=True,
    )

    coefficient_r = fields.Boolean(
        compute="_compute_simplified_tax",
        store=True,
        readonly=True,
    )

    coefficient_r_percent = fields.Float(
        compute="_compute_simplified_tax",
        string="Coefficient R (%)",
        store=True,
        readonly=True,
    )

    simples_ibs_cbs_regime = fields.Selection(
        selection=SIMPLES_IBS_CBS_REGIME,
        string="IBS/CBS Regime",
        default=SIMPLES_IBS_CBS_REGIME_UNIFIED,
        help="How a Simples Nacional company assesses IBS and CBS: within the "
        "DAS or under the regular regime (half-yearly option).",
    )

    ibpt_api = fields.Boolean(string="Use IBPT API", default=False)

    ibpt_token = fields.Char()

    ibpt_update_days = fields.Integer(string="IBPT Token Updates", default=15)

    accountant_id = fields.Many2one(comodel_name="res.partner", string="Accountant")

    accounting_office = fields.Many2one(comodel_name="res.partner")

    technical_support_id = fields.Many2one(
        comodel_name="res.partner", string="Technical Support"
    )

    piscofins_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax.pis.cofins",
        string="PIS/COFINS",
        domain="[('piscofins_type', '=', 'company')]",
    )

    pis_cofins_sunset_block = fields.Boolean(
        string="Block PIS/COFINS after the tax reform sunset date",
        default=False,
    )

    # Computed domains replace parent.tax_framework (Odoo 17 client-side JS).
    # Odoo 18 evaluates Many2one domains server-side; parent. is invalid there.
    piscofins_id_domain = fields.Json(compute="_compute_piscofins_id_domain")
    tax_ipi_id_domain = fields.Json(compute="_compute_tax_ipi_id_domain")
    tax_icms_id_domain = fields.Json(compute="_compute_tax_icms_id_domain")

    tax_cofins_wh_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default COFINS RET",
        domain=[("tax_domain", "=", TAX_DOMAIN_COFINS_WH)],
    )

    tax_pis_wh_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default PIS RET",
        domain=[("tax_domain", "=", TAX_DOMAIN_PIS_WH)],
    )

    tax_csll_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default CSLL",
        domain=[("tax_domain", "=", TAX_DOMAIN_CSLL)],
    )

    tax_csll_wh_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default CSLL RET",
        domain=[("tax_domain", "=", TAX_DOMAIN_CSLL_WH)],
    )

    ripi = fields.Boolean(string="RIPI")

    tax_ipi_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default IPI",
        domain=[("tax_domain", "=", TAX_DOMAIN_IPI)],
    )

    tax_icms_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default ICMS",
        domain=[("tax_domain", "in", (TAX_DOMAIN_ICMS, TAX_DOMAIN_ICMS_SN))],
    )

    icms_regulation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.icms.regulation", string="ICMS Regulation"
    )

    tax_issqn_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default ISSQN",
        domain=[("tax_domain", "=", TAX_DOMAIN_ISSQN)],
    )

    tax_issqn_wh_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default ISSQN RET",
        domain=[("tax_domain", "=", TAX_DOMAIN_ISSQN_WH)],
    )

    tax_irpj_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default IRPJ",
        domain=[("tax_domain", "=", TAX_DOMAIN_IRPJ)],
    )

    tax_irpj_wh_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default IRPJ RET",
        domain=[("tax_domain", "=", TAX_DOMAIN_IRPJ_WH)],
    )

    tax_inss_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default INSS",
        domain=[("tax_domain", "=", TAX_DOMAIN_INSS)],
    )

    tax_inss_wh_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax",
        string="Default INSS RET",
        domain=[("tax_domain", "=", TAX_DOMAIN_INSS_WH)],
    )

    tax_classification_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax.classification",
        string="Default Tax Classification",
    )

    tax_definition_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.tax.definition",
        inverse_name="company_id",
        string="Tax Definition",
    )

    processador_edoc = fields.Selection(
        selection=PROCESSADOR,
        string="Processador documentos eletrônicos",
        default=PROCESSADOR_NENHUM,
    )

    document_type_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document.type", string="Default Document Type"
    )

    document_save_disk = fields.Boolean(
        string="Save Documents to disk",
        default=True,
    )

    delivery_costs = fields.Selection(
        selection=[("line", "By Line"), ("total", "By Total")],
        help="Define if costs of Insurance, Freight and Other Costs"
        " should be informed by Line or by Total.",
        default="line",
    )

    # Printed reports (quotations, orders, invoices)
    report_company_fiscal_data = fields.Boolean(
        string="Company Fiscal Data",
        default=True,
    )

    report_tax_framework = fields.Boolean(
        string="Company Tax Framework",
        default=True,
    )

    report_partner_fiscal_data = fields.Boolean(
        string="Customer and Vendor Fiscal Data",
        default=True,
    )

    report_fiscal_operation = fields.Boolean(
        string="Fiscal Operation",
        default=True,
    )

    report_line_classification = fields.Boolean(
        string="Line Fiscal Classification",
        default=True,
    )

    report_line_cfop = fields.Boolean(
        string="Line CFOP",
        default=True,
    )

    report_line_operation_line = fields.Boolean(
        string="Line Fiscal Operation Line",
        default=True,
    )

    report_fiscal_totals = fields.Boolean(
        string="Fiscal Totals Summary",
        default=True,
    )

    report_withholding_display = fields.Selection(
        selection=[("detailed", "One line per tax"), ("grouped", "A single line")],
        string="Withholdings",
        default="detailed",
    )

    report_included_taxes = fields.Boolean(
        string="Taxes Included in the Price",
        default=True,
    )

    def _get_report_option(self, option):
        """Printed report option, which only applies to Brazilian companies."""
        self.ensure_one()
        return self.country_id.code == "BR" and self[option]

    def _del_tax_definition(self, tax_domain):
        tax_def = self.tax_definition_ids.filtered(
            lambda d: d.tax_group_id.tax_domain != tax_domain
        )
        self.tax_definition_ids = tax_def

    def _set_tax_definition(self, tax):
        tax_def = self.tax_definition_ids.filtered(
            lambda d: d.tax_group_id == tax.tax_group_id
        )

        tax_def_values = {
            "type_in_out": "out",
            "tax_group_id": tax.tax_group_id.id,
            "is_taxed": True,
            "is_debit_credit": True,
            "custom_tax": True,
            "tax_id": tax.id,
            "cst_id": tax.cst_out_id.id,
            "company_id": self._origin.id,
        }

        if tax_def:
            tax_def.update(tax_def_values)
        else:
            self.tax_definition_ids |= self.tax_definition_ids.create(tax_def_values)

    @api.depends("tax_framework")
    def _compute_piscofins_id_domain(self):
        sn_ref = self.env.ref(
            "l10n_br_fiscal.tax_pis_cofins_simples_nacional",
            raise_if_not_found=False,
        )
        sn_id = sn_ref.id if sn_ref else 0
        for rec in self:
            base = [("piscofins_type", "=", "company")]
            if rec.tax_framework == TAX_FRAMEWORK_NORMAL:
                rec.piscofins_id_domain = base + [("id", "!=", sn_id)]
            else:
                rec.piscofins_id_domain = base + [("id", "=", sn_id)]

    @api.depends("tax_framework")
    def _compute_tax_ipi_id_domain(self):
        ipi_outros = self.env.ref(
            "l10n_br_fiscal.tax_ipi_outros", raise_if_not_found=False
        )
        tax_group_ipi = self.env.ref(
            "l10n_br_fiscal.tax_group_ipi", raise_if_not_found=False
        )
        outros_id = ipi_outros.id if ipi_outros else 0
        group_id = tax_group_ipi.id if tax_group_ipi else 0
        for rec in self:
            if rec.tax_framework == TAX_FRAMEWORK_NORMAL:
                rec.tax_ipi_id_domain = [
                    ("id", "!=", outros_id),
                    ("tax_group_id", "=", group_id),
                ]
            else:
                rec.tax_ipi_id_domain = [("id", "=", outros_id)]

    @api.depends("tax_framework")
    def _compute_tax_icms_id_domain(self):
        icms_group = self.env.ref(
            "l10n_br_fiscal.tax_group_icms", raise_if_not_found=False
        )
        icmssn_group = self.env.ref(
            "l10n_br_fiscal.tax_group_icmssn", raise_if_not_found=False
        )
        icms_id = icms_group.id if icms_group else 0
        icmssn_id = icmssn_group.id if icmssn_group else 0
        for rec in self:
            if rec.tax_framework == TAX_FRAMEWORK_NORMAL:
                rec.tax_icms_id_domain = [("tax_group_id", "=", icms_id)]
            else:
                rec.tax_icms_id_domain = [("tax_group_id", "=", icmssn_id)]

    @api.onchange("profit_calculation", "tax_framework")
    def _onchange_profit_calculation(self):
        # Get all Simples Nacional default taxes
        sn_piscofins_id = self.env.ref("l10n_br_fiscal.tax_pis_cofins_simples_nacional")

        sn_tax_icms_id = self.env.ref("l10n_br_fiscal.tax_icms_sn_com_credito")

        # If Tax Framework is Simples Nacional
        if self.tax_framework in TAX_FRAMEWORK_SIMPLES_ALL:
            # Set taxes
            self.piscofins_id = sn_piscofins_id
            self.tax_icms_id = sn_tax_icms_id

        # If Tax Framework is Regine Normal
        if self.tax_framework == TAX_FRAMEWORK_NORMAL:
            pis_cofins_refs = {
                "real": self.env.ref("l10n_br_fiscal.tax_pis_cofins_nao_columativo"),
                "presumed": self.env.ref("l10n_br_fiscal.tax_pis_cofins_columativo"),
                "arbitrary": self.env.ref("l10n_br_fiscal.tax_pis_cofins_columativo"),
            }

            self.piscofins_id = pis_cofins_refs.get(self.profit_calculation)
            self.tax_icms_id = False

        self._onchange_piscofins_id()
        self._onchange_tax_classification_id()
        self._onchange_ripi()
        self._onchange_tax_ipi_id()
        self._onchange_tax_icms_id()
        self._onchange_tax_issqn_id()
        self._onchange_tax_csll_id()
        self._onchange_tax_irpj_id()
        self._onchange_tax_inss_id()

        self._onchange_tax_issqn_wh_id()
        self._onchange_tax_pis_wh_id()
        self._onchange_tax_cofins_wh_id()
        self._onchange_tax_csll_wh_id()
        self._onchange_tax_irpj_wh_id()
        self._onchange_tax_inss_wh_id()

    @api.onchange("is_industry")
    def _onchange_is_industry(self):
        if self.is_industry and self.tax_framework == TAX_FRAMEWORK_SIMPLES:
            self.ripi = True
        else:
            self.ripi = False

    @api.onchange("ripi")
    def _onchange_ripi(self):
        if not self.ripi and self.tax_framework == TAX_FRAMEWORK_NORMAL:
            self.tax_ipi_id = self.env.ref("l10n_br_fiscal.tax_ipi_nt")
        elif self.tax_framework in TAX_FRAMEWORK_SIMPLES_ALL:
            self.tax_ipi_id = self.env.ref("l10n_br_fiscal.tax_ipi_outros")
            self.ripi = False
        else:
            self.tax_ipi_id = False

    @api.onchange("piscofins_id")
    def _onchange_piscofins_id(self):
        if self.piscofins_id:
            self._set_tax_definition(self.piscofins_id.tax_cofins_id)
            self._set_tax_definition(self.piscofins_id.tax_pis_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_PIS)
            self._del_tax_definition(TAX_DOMAIN_COFINS)

    @api.onchange("tax_pis_wh_id")
    def _onchange_tax_pis_wh_id(self):
        if self.tax_pis_wh_id:
            self._set_tax_definition(self.tax_pis_wh_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_PIS_WH)

    @api.onchange("tax_cofins_wh_id")
    def _onchange_tax_cofins_wh_id(self):
        if self.tax_cofins_wh_id:
            self._set_tax_definition(self.tax_cofins_wh_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_COFINS_WH)

    @api.onchange("tax_csll_id")
    def _onchange_tax_csll_id(self):
        if self.tax_csll_id:
            self._set_tax_definition(self.tax_csll_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_CSLL)

    @api.onchange("tax_csll_wh_id")
    def _onchange_tax_csll_wh_id(self):
        if self.tax_csll_wh_id:
            self._set_tax_definition(self.tax_csll_wh_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_CSLL_WH)

    @api.onchange("tax_ipi_id")
    def _onchange_tax_ipi_id(self):
        if self.tax_ipi_id:
            self._set_tax_definition(self.tax_ipi_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_IPI)

    @api.onchange("tax_icms_id")
    def _onchange_tax_icms_id(self):
        if self.tax_icms_id:
            self._set_tax_definition(self.tax_icms_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_ICMS)
            self._del_tax_definition(TAX_DOMAIN_ICMS_SN)

    @api.onchange("tax_issqn_id")
    def _onchange_tax_issqn_id(self):
        if self.tax_issqn_id:
            self._set_tax_definition(self.tax_issqn_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_ISSQN)

    @api.onchange("tax_issqn_wh_id")
    def _onchange_tax_issqn_wh_id(self):
        if self.tax_issqn_wh_id:
            self._set_tax_definition(self.tax_issqn_wh_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_ISSQN_WH)

    @api.onchange("tax_irpj_id")
    def _onchange_tax_irpj_id(self):
        if self.tax_irpj_id:
            self._set_tax_definition(self.tax_irpj_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_IRPJ)

    @api.onchange("tax_irpj_wh_id")
    def _onchange_tax_irpj_wh_id(self):
        if self.tax_irpj_wh_id:
            self._set_tax_definition(self.tax_irpj_wh_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_IRPJ_WH)

    @api.onchange("tax_inss_id")
    def _onchange_tax_inss_id(self):
        if self.tax_inss_id:
            self._set_tax_definition(self.tax_inss_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_INSS)

    @api.onchange("tax_inss_wh_id")
    def _onchange_tax_inss_wh_id(self):
        if self.tax_inss_wh_id:
            self._set_tax_definition(self.tax_inss_wh_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_INSS_WH)

    @api.depends("annual_revenue", "payroll_amount", "partner_id.cnae_main_id")
    def _compute_simplified_tax(self):
        for record in self:
            record._calculate_coefficient_r()
            annex = record._get_main_activity_simplified_tax()
            record.simplified_tax_id = annex
            record.simplified_tax_range_id = annex._get_range(record.annual_revenue)

    def _compute_simplified_tax_ids(self):
        annexes = self.env["l10n_br_fiscal.simplified.tax"].search([])
        for record in self:
            record.simplified_tax_ids = annexes

    def _get_main_activity_simplified_tax(self):
        """Return the annex of the Simples Nacional of the main activity of the
        company, found from its main CNAE.

        The CNAE is read on the partner of the company: the cnae_main_id of
        the company mirrors it through the address computation of the core,
        which declares no dependency, so its cached value may be stale.

        The CNAEs of the services the R factor moves between the Annex III and
        the Annex V (LC 123/2006, art. 18, § 5º-J and § 5º-M) belong to both
        annexes, and the R factor of the company tells which one applies. A
        CNAE listed in two annexes the R factor does not tell apart gets the
        first one.
        """
        self.ensure_one()
        annexes = self.env["l10n_br_fiscal.simplified.tax"]
        cnae = self.partner_id.cnae_main_id
        if cnae:
            annexes = annexes.search([("cnae_ids", "=", cnae.id)])
        if len(annexes) > 1:
            annexes = (
                annexes.filtered(lambda a: a.coefficient_r == self.coefficient_r)
                or annexes
            )
        return annexes[:1]

    def _get_simplified_tax(self, cfop):
        """Return the annex of the Simples Nacional that taxes an operation
        with the given CFOP.

        Resale is taxed by the Annex I and the goods industrialized by the
        company by the Annex II (LC 123/2006, art. 18, § 4º, I and II), which
        includes the industrialization ordered by a third party. When the CFOP
        tells neither (e.g. 5910, 5949) or there is none, as for services, the
        annex of the main activity of the company applies, and failing that the
        Annex II for an industry or the Annex I otherwise.
        """
        self.ensure_one()
        type_move = cfop.type_move if cfop else False
        code = cfop.code if cfop else False
        if type_move == "sale_commerce":
            xmlid = SIMPLIFIED_TAX_ANNEX_COMMERCE
        elif (
            type_move == "sale_industry"
            or code in CFOP_INDUSTRIALIZATION_FOR_THIRD_PARTY
        ):
            xmlid = SIMPLIFIED_TAX_ANNEX_INDUSTRY
        elif self.simplified_tax_id:
            return self.simplified_tax_id
        elif self.is_industry:
            xmlid = SIMPLIFIED_TAX_ANNEX_INDUSTRY
        else:
            xmlid = SIMPLIFIED_TAX_ANNEX_COMMERCE
        return (
            self.env.ref(xmlid, raise_if_not_found=False)
            or self.env["l10n_br_fiscal.simplified.tax"]
        )

    def _get_simplified_tax_range(self, cfop):
        """Return the range the company currently falls into, in the annex of
        the Simples Nacional that taxes an operation with the given CFOP.
        There is none without a company, as for a line whose company is not
        set yet, nor for a company outside the Simples Nacional, the MEI and
        the company above the sublimit included, which grant no ICMS credit
        of the Simples Nacional (LC 123/2006, art. 23, § 4º, I)."""
        if len(self) != 1 or self.tax_framework != TAX_FRAMEWORK_SIMPLES:
            return self.env["l10n_br_fiscal.simplified.tax.range"]
        return self._get_simplified_tax(cfop)._get_range(self.annual_revenue)

    def _calculate_coefficient_r(self):
        """R factor: payroll over gross revenue of the last 12 months. From
        28% on, the services of the LC 123/2006, art. 18, § 5º-I are taxed by
        the Annex III instead of the Annex V (§ 5º-J)."""
        for record in self:
            coefficient_r_percent = 0.0
            if record.payroll_amount and record.annual_revenue:
                coefficient_r_percent = record.payroll_amount / record.annual_revenue
            record.coefficient_r_percent = coefficient_r_percent
            record.coefficient_r = coefficient_r_percent >= COEFFICIENT_R

    def _get_pis_cofins_sunset_date(self):
        """The PIS/COFINS sunset date, kept purely as the
        ``l10n_br_fiscal.pis_cofins_sunset_date`` system parameter
        (format YYYY-MM-DD, installed with a default value by
        data/ir_config_parameter.xml) rather than a constant in the code,
        since the tax reform's schedule may still change."""
        param = (
            self.env["ir.config_parameter"]
            .sudo()
            .get_param("l10n_br_fiscal.pis_cofins_sunset_date")
        )
        return fields.Date.to_date(param)

    def _check_pis_cofins_sunset_block(self, document, has_pis_cofins):
        """Shared rule for the sale/purchase order and invoice
        pis_cofins_sunset_block checks: raise when the company opted in
        and the caller found PIS/COFINS on or after the sunset date."""
        self.ensure_one()
        if self.pis_cofins_sunset_block and has_pis_cofins:
            self._raise_pis_cofins_sunset_block(document)

    def _raise_pis_cofins_sunset_block(self, document):
        """Shared error for documents blocked by pis_cofins_sunset_block."""
        self.ensure_one()
        raise UserError(
            self.env._(
                "Cannot validate %(document)s: it has PIS/COFINS taxes dated on "
                'or after %(date)s. Uncheck "%(setting)s" in the fiscal '
                "settings to allow it.",
                document=document.display_name,
                date=format_date(self.env, self._get_pis_cofins_sunset_date()),
                setting=self._fields["pis_cofins_sunset_block"]._description_string(
                    self.env
                ),
            )
        )

    @api.onchange("tax_classification_id")
    def _onchange_tax_classification_id(self):
        if self.tax_classification_id:
            self._set_tax_definition(self.tax_classification_id.tax_cbs_id)
            self._set_tax_definition(self.tax_classification_id.tax_ibs_id)
        else:
            self._del_tax_definition(TAX_DOMAIN_CBS)
            self._del_tax_definition(TAX_DOMAIN_IBS)
