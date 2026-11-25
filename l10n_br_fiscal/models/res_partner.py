# Copyright (C) 2009 - TODAY Renato Lima - Akretion
# Copyright (C) 2020 - TODAY Luis Felipe Mileo - KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from erpbrasil.base.fiscal import cnpj_cpf

from odoo import api, fields, models

from ..constants.fiscal import (
    FINAL_CUSTOMER,
    FINAL_CUSTOMER_NO,
    NFE_IND_IE_DEST,
    NFE_IND_IE_DEST_2,
    NFE_IND_IE_DEST_9,
    NFE_IND_IE_DEST_DEFAULT,
    PUBLIC_ENTIRY_TYPE,
    TAX_FRAMEWORK,
    TAX_FRAMEWORK_NORMAL,
)


class ResPartner(models.Model):
    _inherit = "res.partner"

    @api.model
    def _default_fiscal_profile_id(self, is_company=False):
        """Define o valor padão para o campo tipo fiscal, por padrão pega
        o tipo fiscal para não contribuinte já que quando é criado um novo
        parceiro o valor do campo is_company é false"""
        return self.env["l10n_br_fiscal.partner.profile"].search(
            [("default", "=", True), ("is_company", "=", is_company)], limit=1
        )

    tax_framework = fields.Selection(
        selection=TAX_FRAMEWORK,
        default=TAX_FRAMEWORK_NORMAL,
        tracking=True,
    )

    legal_nature_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.legal.nature",
    )

    cnae_main_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cnae",
        domain=[("internal_type", "=", "normal")],
        string="Main CNAE",
    )

    cnae_secondary_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.cnae",
        domain="[('internal_type', '=', 'normal'), ('id', '!=', cnae_main_id)]",
        string="Secondary CNAEs",
    )

    ind_ie_dest = fields.Selection(
        selection=NFE_IND_IE_DEST,
        string="Contribuinte do ICMS",
        required=True,
        default=NFE_IND_IE_DEST_DEFAULT,
        tracking=True,
    )

    fiscal_profile_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.partner.profile",
        string="Fiscal Partner Profile",
        inverse="_inverse_fiscal_profile",
        domain="[('is_company', '=', is_company)]",
        default=lambda self: self._default_fiscal_profile_id(),
        tracking=True,
    )

    is_public_entity = fields.Boolean(
        string="Public Entity",
        help="Indicates whether the entity in question is a "
        "public organization or government-related entity. It encompasses a "
        "range of entities such as municipal governments, state-owned "
        "enterprises (where the government is the largest shareholder), and "
        "other government-controlled organizations.",
    )

    public_entity_type = fields.Selection(
        selection=PUBLIC_ENTIRY_TYPE,
        string="Tipo de Entidade Governamental",
    )

    ind_final = fields.Selection(
        selection=FINAL_CUSTOMER,
        string="Final Consumption Operation",
        default=FINAL_CUSTOMER_NO,
        tracking=True,
    )

    vat = fields.Char(
        tracking=True,
    )

    l10n_br_ie_code = fields.Char(
        tracking=True,
    )

    l10n_br_im_code = fields.Char(
        tracking=True,
    )

    is_company = fields.Boolean(
        tracking=True,
    )

    state_id = fields.Many2one(
        tracking=True,
    )

    city_id = fields.Many2one(
        tracking=True,
    )

    rntrc_code = fields.Char(string="RNTRC Code", size=12, tracking=True)

    nif_motive_absence = fields.Selection(
        selection=[
            ("0", "Not informed in the origin note"),
            ("1", "Exemption from NIF"),
            ("2", "NIF not required"),
        ],
        default=False,
        string="NIF motive absence",
    )

    show_l10n_br_fiscal = fields.Boolean(
        compute="_compute_show_l10n_br_fiscal",
        help="Should display the Fiscal tab? True for Brazilian partners and "
        "for any partner when the current company is Brazilian.",
    )

    @api.depends("show_l10n_br")
    @api.depends_context("company")
    def _compute_show_l10n_br_fiscal(self):
        company_br = self.env.company.country_id.code == "BR"
        for record in self:
            record.show_l10n_br_fiscal = record.show_l10n_br or company_br

    def _inverse_fiscal_profile(self):
        for p in self:
            p._onchange_fiscal_profile_id()

    @api.onchange("is_company")
    def _onchange_is_company(self):
        for p in self:
            p.fiscal_profile_id = p._default_fiscal_profile_id(p.is_company)
            p._onchange_fiscal_profile_id()

    @api.onchange("fiscal_profile_id")
    def _onchange_fiscal_profile_id(self):
        for p in self:
            if p.fiscal_profile_id:
                p.tax_framework = p.fiscal_profile_id.tax_framework
                p.ind_ie_dest = p.fiscal_profile_id.ind_ie_dest
                p.is_public_entity = p.fiscal_profile_id.is_public_entity
                p.public_entity_type = p.fiscal_profile_id.public_entity_type

    @api.onchange("ind_ie_dest")
    def _onchange_ind_ie_dest(self):
        for p in self:
            if p.ind_ie_dest == NFE_IND_IE_DEST_9:
                p.l10n_br_ie_code = False
                p.state_tax_number_ids = False

    def _get_report_fiscal_data(self, tax_framework=False):
        """Lines with the fiscal identification printed on the reports."""
        self.ensure_one()
        lines = []
        if self.legal_name and self.legal_name != self.name:
            lines.append(self.legal_name)
        numbers = []
        if self.vat:
            label = "CNPJ" if self.is_company else "CPF"
            numbers.append(f"{label} {cnpj_cpf.formata(self.vat)}")
        if self.l10n_br_ie_code:
            numbers.append(f"IE {self.l10n_br_ie_code}")
        elif self.ind_ie_dest == NFE_IND_IE_DEST_2:
            numbers.append(self.env._("IE: exempt"))
        elif self.ind_ie_dest == NFE_IND_IE_DEST_9:
            numbers.append(self.env._("ICMS non-taxpayer"))
        if self.l10n_br_im_code:
            numbers.append(f"IM {self.l10n_br_im_code}")
        if numbers:
            lines.append(" | ".join(numbers))
        if tax_framework and self.tax_framework:
            label = dict(self._fields["tax_framework"]._description_selection(self.env))
            lines.append(
                self.env._(
                    "Tax framework: %s",
                    label[self.tax_framework].split(" - ", 1)[-1],
                )
            )
        return lines

    @api.model
    def _commercial_fields(self):
        return super()._commercial_fields() + [
            "tax_framework",
            "cnae_main_id",
            "ind_ie_dest",
            "fiscal_profile_id",
            "ind_final",
            "l10n_br_ie_code",
            "l10n_br_im_code",
        ]
