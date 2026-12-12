# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com>
# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from erpbrasil.base.misc import punctuation_rm

from odoo import api, fields

from odoo.addons.spec_driven_model.models import spec_models


class ResPartner(spec_models.SpecModel):
    _name = "res.partner"
    _inherit = [
        "res.partner",
        "nfse.10.tcinfopessoa",
        "nfse.10.tcendereco",
        "nfse.10.tcenderecosimples",
        "nfse.10.tcenderext",
    ]

    _nfse10_binding_type_end = "Tcendereco"  # ", 'TcenderecoSimples', 'TcinfoPessoa'
    _nfse10_binding_type_toma = "TcinfoPessoa"  # ", 'TcenderecoSimples', 'TcinfoPessoa'

    nfse10_CNPJ = fields.Char(
        compute="_compute_nfse10_data", store=True, compute_sudo=True
    )
    nfse10_CPF = fields.Char(
        compute="_compute_nfse10_data", store=True, compute_sudo=True
    )
    nfse10_xNome = fields.Char(compute="_compute_nfse10_xNome")
    nfse10_IM = fields.Char(related="l10n_br_im_code")
    nfse10_email = fields.Char(related="email")
    nfse10_fone = fields.Char(
        compute="_compute_nfse10_data", store=True, compute_sudo=True
    )

    # Address mapping (from tcendereco / tcenderecosimples)
    nfse10_xLgr = fields.Char(related="street_name")
    nfse10_nro = fields.Char(related="street_number")
    nfse10_xCpl = fields.Char(related="street2")
    nfse10_xBairro = fields.Char(related="district")
    nfse10_cMun = fields.Char(related="city_id.ibge_code")
    nfse10_CEP = fields.Char(
        compute="_compute_nfse10_data", store=True, compute_sudo=True
    )

    nfse10_end = fields.Many2one("res.partner", compute="_compute_nfse10_end")
    nfse10_endNac = fields.Many2one("res.partner", compute="_compute_nfse10_end")
    # Address abroad (TCEnderExt): the choice of the leiaute is endNac or endExt,
    # never both, and a taker abroad has no municipality code to put in endNac.
    nfse10_endExt = fields.Many2one("res.partner", compute="_compute_nfse10_end")
    nfse10_cPais = fields.Char(related="country_id.code")
    nfse10_cEndPost = fields.Char(related="zip")
    nfse10_xCidade = fields.Char(related="city")
    nfse10_xEstProvReg = fields.Char(compute="_compute_nfse10_xEstProvReg")
    nfse10_cNaoNIF = fields.Selection(compute="_compute_nfse10_cNaoNIF")
    nfse10_NIF = fields.Char(compute="_compute_nfse10_NIF")

    @api.depends("is_company", "cnpj_cpf_stripped", "zip", "phone", "country_id")
    def _compute_nfse10_data(self):
        for rec in self:
            if rec._nfse10_is_abroad():
                # Abroad the document is a NIF, never a CNPJ or a CPF.
                rec.nfse10_CNPJ = False
                rec.nfse10_CPF = False
            elif rec.cnpj_cpf_stripped:
                if rec.is_company:
                    rec.nfse10_CNPJ = rec.cnpj_cpf_stripped
                    rec.nfse10_CPF = False
                else:
                    rec.nfse10_CNPJ = False
                    rec.nfse10_CPF = rec.cnpj_cpf_stripped
            else:
                rec.nfse10_CNPJ = False
                rec.nfse10_CPF = False

            rec.nfse10_CEP = punctuation_rm(rec.zip)
            rec.nfse10_fone = punctuation_rm(rec.phone or "").replace(" ", "")

    @api.depends("legal_name", "name")
    def _compute_nfse10_xNome(self):
        for rec in self:
            rec.nfse10_xNome = rec.legal_name or rec.name

    @api.depends("state_id", "city")
    def _compute_nfse10_xEstProvReg(self):
        for rec in self:
            # Many countries have no states in Odoo (GB, FR, SG): the leiaute
            # takes a region, so the city stands in.
            rec.nfse10_xEstProvReg = rec.state_id.name or rec.city

    @api.depends(
        "street_name",
        "street_number",
        "district",
        "city_id",
        "city",
        "zip",
        "country_id",
    )
    def _compute_nfse10_end(self):
        for rec in self:
            # `toma/end` is optional in the leiaute (nfelib TcinfoPessoa.end has
            # no required flag), while its children are: exporting the group for
            # a partner without address makes the DPS fail schema validation
            # ("endNac: Missing child element(s). Expected is (cMun)", "end:
            # Missing child element(s). Expected is (xLgr)"). A taker identified
            # only by its CNPJ is common, so leave the group out instead.
            if rec._nfse10_is_abroad():
                # A taker abroad is declared with endExt (country, postal code,
                # city and region), never with endNac, which asks for the
                # municipality code (E0242, EM033).
                has_address = bool(
                    rec.street_name and rec.city and (rec.zip or "").strip()
                )
                rec.nfse10_end = rec.id if has_address else False
                rec.nfse10_endNac = False
                rec.nfse10_endExt = rec.id if has_address else False
                continue
            has_address = bool(rec.street_name and rec.city_id)
            rec.nfse10_end = rec.id if has_address else False
            rec.nfse10_endNac = rec.id if has_address else False
            rec.nfse10_endExt = False

    def _nfse10_is_abroad(self):
        return bool(self.country_id) and self.country_id.code != "BR"

    @api.depends("country_id", "vat", "nif_motive_absence")
    def _compute_nfse10_cNaoNIF(self):
        for rec in self:
            if not rec._nfse10_is_abroad() or rec.nfse10_NIF:
                rec.nfse10_cNaoNIF = False
            else:
                # 0 not informed, 1 exemption from NIF, 2 NIF not required
                rec.nfse10_cNaoNIF = rec.nif_motive_absence or "1"

    @api.depends("country_id", "vat")
    def _compute_nfse10_NIF(self):
        for rec in self:
            rec.nfse10_NIF = rec.vat if rec._nfse10_is_abroad() else False

    def _export_value_nfse10_nro(self, class_obj, field_spec, export_value=None):
        # The leiaute asks for a number abroad, where many addresses have
        # none: "S/N" says there is no number.
        if self._nfse10_is_abroad() and not self.street_number:
            return "S/N"
        return None

    def _export_value_nfse10_xBairro(self, class_obj, field_spec, export_value=None):
        # The leiaute asks for a district abroad too, where many addresses
        # have none: the city stands in.
        if self._nfse10_is_abroad() and not self.district:
            return self.city
        return None

    def _export_m2o_nfse10_end(self, xsd_required, class_obj):
        # Extract flattened address fields from self when exporting <end>
        return self._build_binding(
            class_name=class_obj._fields["nfse10_end"].comodel_name,
            field_name="nfse10_end",
        )

    def _export_m2o_nfse10_endNac(self, xsd_required, class_obj):
        # endNac and endExt are a choice: only the one the partner fills
        if not self.nfse10_endNac:
            return False
        return self._build_binding(
            class_name=class_obj._fields["nfse10_endNac"].comodel_name,
            field_name="nfse10_endNac",
        )

    def _export_m2o_nfse10_endExt(self, xsd_required, class_obj):
        # A taker abroad is declared with endExt, never with endNac
        if not self.nfse10_endExt:
            return False
        return self._build_binding(
            class_name=class_obj._fields["nfse10_endExt"].comodel_name,
            field_name="nfse10_endExt",
        )
