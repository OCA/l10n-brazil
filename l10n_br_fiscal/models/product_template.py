# Copyright (C) 2013  Renato Lima - Akretion <renato.lima@akretion.com.br>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import api, fields, models

from ..constants.fiscal import (
    NCM_FOR_SERVICE_REF,
    PRODUCT_FISCAL_TYPE,
    PRODUCT_FISCAL_TYPE_SERVICE,
    TAX_DOMAIN_ICMS,
    TAX_ICMS_OR_ISSQN,
)
from ..constants.icms import ICMS_ORIGIN, ICMS_ORIGIN_DEFAULT


class ProductTemplate(models.Model):
    _name = "product.template"
    _inherit = ["product.template", "l10n_br_fiscal.product.mixin"]

    def _get_default_ncm_id(self):
        fiscal_type = self.env.context.get("default_fiscal_type")
        if fiscal_type == PRODUCT_FISCAL_TYPE_SERVICE:
            return self.env.ref(NCM_FOR_SERVICE_REF)

    def copy_data(self, default=None):
        vals_list = super().copy_data(default=default)
        for template, vals in zip(self, vals_list, strict=False):
            # company_dependent fields are not copied by default by the ORM
            vals.setdefault("fiscal_type", template.fiscal_type)
        return vals_list

    @api.depends("nbs_id")
    def _compute_operation_indicator_id(self):
        for product in self:
            # an NBS without a default keeps the indicator chosen by hand
            product.operation_indicator_id = (
                product.nbs_id.operation_indicator_id or product.operation_indicator_id
            )

    fiscal_type = fields.Selection(
        selection=PRODUCT_FISCAL_TYPE,
        company_dependent=True,
    )

    icms_origin = fields.Selection(
        selection=ICMS_ORIGIN,
        string="ICMS Origin",
        company_dependent=True,
        default=ICMS_ORIGIN_DEFAULT,
    )

    ncm_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.ncm",
        index=True,
        default=_get_default_ncm_id,
        string="NCM",
        compute="_compute_ncm_id",
        store=True,
        readonly=False,
    )

    nbm_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.nbm", index=True, string="NBM"
    )

    tax_icms_or_issqn = fields.Selection(
        selection=TAX_ICMS_OR_ISSQN,
        string="ICMS or ISSQN Tax",
        default=TAX_DOMAIN_ICMS,
        compute="_compute_tax_icms_or_issqn",
        store=True,
        readonly=False,
    )

    fiscal_genre_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.product.genre",
        string="Fiscal Product Genre",
        compute="_compute_fiscal_genre_id",
        store=True,
        readonly=False,
    )

    service_type_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.service.type",
        string="Service Type LC 166",
        domain="[('internal_type', '=', 'normal')]",
    )

    city_taxation_code_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.city.taxation.code", string="City Taxation Code"
    )

    national_taxation_code_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.national.taxation.code",
        string="National Taxation Code",
    )

    fiscal_genre_code = fields.Char(
        related="fiscal_genre_id.code",
        store=True,
        string="Fiscal Product Genre Code",
    )

    ipi_guideline_class_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax.ipi.guideline.class",
        string="IPI Guideline Class",
    )

    ipi_control_seal_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.tax.ipi.control.seal", string="IPI Control Seal"
    )

    nbs_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.nbs", index=True, string="NBS"
    )

    operation_indicator_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation.indicator",
        compute="_compute_operation_indicator_id",
        store=True,
        readonly=False,
        precompute=True,
        help="Defaults from the NBS' Operation Indicator when the NBS is "
        "set. Can still be selected manually when the NBS has none.",
    )

    cest_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cest",
        index=True,
        string="CEST",
        domain="[('ncm_ids', '=', ncm_id)]",
    )

    uoe_id = fields.Many2one(
        comodel_name="uom.uom",
        related="ncm_id.uoe_id",
        store=True,
        string="Export UoM",
    )

    uoe_factor = fields.Float(
        string="Export UoM Factor",
        default=1.00,
        help="Quantity in the export unit of the NCM for each unit of the "
        "product, such as 50 for a bag of 50 kg. Used in foreign trade "
        "operations when the unit of the product has no conversion to it.",
    )

    uot_id = fields.Many2one(comodel_name="uom.uom", string="Tax UoM")

    uot_factor = fields.Float(string="Tax UoM Factor")
