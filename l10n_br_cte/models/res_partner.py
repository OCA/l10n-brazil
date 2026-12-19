# Copyright 2023 KMEE INFORMATICA LTDA
# Copyright 2024 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from erpbrasil.base.fiscal import cnpj_cpf

from odoo import api, fields

from odoo.addons.spec_driven_model.models import spec_models

_logger = logging.getLogger(__name__)

try:
    from erpbrasil.base.misc import format_zipcode, punctuation_rm
except ImportError:
    _logger.error("Biblioteca erpbrasil.base não instalada")


class ResPartner(spec_models.SpecModel):
    _name = "res.partner"
    _inherit = [
        "res.partner",
        "cte.40.tendereco",
        "cte.40.tlocal",
        "cte.40.tendeemi",
        "cte.40.tcte_dest",
        "cte.40.tcte_rem",
        "cte.40.exped",
        "cte.40.receb",
        "cte.40.tresptec",
        "cte.40.tenderfer",
        "cteos.40.tcteos_toma",
        "cteos.40.tendeemi",
        "cteos.40.tendereco",
    ]
    _cte_search_keys = ["cte40_CNPJ", "cte40_CPF", "cte40_xNome"]
    _cte40_odoo_module = (
        "odoo.addons.l10n_br_cte_spec.models.v4_0.cte_modal_dutoviario_v4_00"
    )

    @api.model
    def _prepare_import_dict(
        self, values, model=None, parent_dict=None, defaults_model=None
    ):
        values = super()._prepare_import_dict(
            values, model, parent_dict, defaults_model
        )
        if not values.get("name") and values.get("legal_name"):
            values["name"] = values["legal_name"]
        return values

    # cte.40.tlocal / cte.40.enderEmit / 'cte.40.enderDest
    # TODO: may be not store=True -> then override match

    cte40_cInt = fields.Char(
        string="Código interno da Ferrovia envolvida",
        help="Código interno da Ferrovia envolvida\nUso da transportadora",
    )

    cte40_CNPJ = fields.Char(
        compute="_compute_cte_stored_data",
        inverse="_inverse_cte40_CNPJ",
        store=True,
        compute_sudo=True,
    )
    cte40_CPF = fields.Char(
        compute="_compute_cte_stored_data",
        inverse="_inverse_cte40_CPF",
        store=True,
        compute_sudo=True,
    )
    cte40_xLgr = fields.Char(
        readonly=True,
        compute="_compute_cte40_ender",
        inverse="_inverse_cte40_ender",
        compute_sudo=True,
    )
    cte40_nro = fields.Char(
        readonly=True,
        compute="_compute_cte40_ender",
        inverse="_inverse_cte40_ender",
        compute_sudo=True,
    )
    cte40_xCpl = fields.Char(
        readonly=True,
        compute="_compute_cte40_ender",
        inverse="_inverse_cte40_ender",
        compute_sudo=True,
    )
    cte40_xBairro = fields.Char(
        readonly=True,
        compute="_compute_cte40_ender",
        inverse="_inverse_cte40_ender",
        compute_sudo=True,
    )
    cte40_cMun = fields.Char(
        readonly=True,
        compute="_compute_cte40_ender",
        inverse="_inverse_cte40_ender",
        compute_sudo=True,
    )
    cte40_xMun = fields.Char(
        readonly=True,
        compute="_compute_cte40_ender",
        inverse="_inverse_cte40_ender",
        compute_sudo=True,
    )
    # Char overriding Selection:
    cte40_UF = fields.Char(
        compute="_compute_cte40_ender",
        inverse="_inverse_cte40_ender",
        compute_sudo=True,
    )

    # Same problem with Tendereco that cte has, it has to use m2o fields
    cte40_enderToma = fields.Many2one(
        comodel_name="res.partner",
        compute="_compute_cte40_enderToma",
        compute_sudo=True,
    )

    # CT-e OS (model 67) party/address — reuse the CT-e (57) mapping
    cteos40_CNPJ = fields.Char(related="cte40_CNPJ")
    cteos40_CPF = fields.Char(related="cte40_CPF")
    cteos40_xNome = fields.Char(related="legal_name")
    cteos40_xLgr = fields.Char(related="cte40_xLgr")
    cteos40_nro = fields.Char(related="cte40_nro")
    cteos40_xCpl = fields.Char(related="cte40_xCpl")
    cteos40_xBairro = fields.Char(related="cte40_xBairro")
    cteos40_cMun = fields.Char(related="cte40_cMun")
    cteos40_xMun = fields.Char(related="cte40_xMun")
    cteos40_UF = fields.Char(related="cte40_UF")
    cteos40_enderToma = fields.Many2one(
        comodel_name="res.partner",
        related="cte40_enderToma",
    )

    cte40_enderReme = fields.Many2one(
        comodel_name="res.partner",
        compute="_compute_cte40_enderReme",
        compute_sudo=True,
    )

    cte40_enderDest = fields.Many2one(
        comodel_name="res.partner",
        compute="_compute_cte40_enderDest",
        compute_sudo=True,
    )

    cte40_enderExped = fields.Many2one(
        comodel_name="res.partner",
        compute="_compute_cte40_enderExped",
        compute_sudo=True,
    )

    cte40_enderReceb = fields.Many2one(
        comodel_name="res.partner",
        compute="_compute_cte40_enderReceb",
        compute_sudo=True,
    )

    cte40_enderFerro = fields.Many2one(
        comodel_name="res.partner",
        compute="_compute_cte40_enderFerro",
        compute_sudo=True,
    )

    # Emit
    cte40_choice_emit = fields.Selection(
        selection=[("cte40_CNPJ", "CNPJ"), ("cte40_CPF", "CPF")],
        string="CNPJ/CPF do Emitente",
        compute="_compute_cte_data",
        compute_sudo=True,
    )

    # cte.40.tendereco
    cte40_CEP = fields.Char(
        compute="_compute_cte_data", inverse="_inverse_cte40_CEP", compute_sudo=True
    )
    cte40_cPais = fields.Char(
        compute="_compute_cte40_ender",
        inverse="_inverse_cte40_ender",
        compute_sudo=True,
    )
    cte40_xPais = fields.Char(
        compute="_compute_cte40_ender",
        inverse="_inverse_cte40_ender",
        compute_sudo=True,
    )
    cte40_fone = fields.Char(
        compute="_compute_cte_data", inverse="_inverse_cte40_fone", compute_sudo=True
    )

    # cte.40.dest
    cte40_xNome = fields.Char(related="legal_name")
    cte40_xFant = fields.Char(related="name", string="Nome Fantasia")
    cte40_IE = fields.Char(
        compute="_compute_cte_data",
        inverse="_inverse_cte40_IE",
        compute_sudo=True,
    )
    cte40_ISUF = fields.Char(related="l10n_br_isuf_code")
    cte40_email = fields.Char(related="email")
    cte40_xEnder = fields.Char(
        compute="_compute_cte40_xEnder",
        compute_sudo=True,
    )

    # cte.40.infresptec
    cte40_xContato = fields.Char(related="legal_name")

    cte40_choice_tlocal = fields.Selection(
        selection=[("cte40_CNPJ", "CNPJ"), ("cte40_CPF", "CPF")],
        string="CNPJ/CPF do Parceiro",
        compute="_compute_cte_data",
        compute_sudo=True,
    )

    cte40_choice_toma = fields.Selection(
        selection=[
            ("cte40_CNPJ", "CNPJ"),
            ("cte40_CPF", "CPF"),
            ("cte40_idEstrangeiro", "idEstrangeiro"),
        ],
        compute="_compute_cte_data",
        compute_sudo=True,
        string="CNPJ/CPF/idEstrangeiro",
    )

    cte40_choice_dest = fields.Selection(
        selection=[
            ("cte40_CNPJ", "CNPJ"),
            ("cte40_CPF", "CPF"),
            ("cte40_idEstrangeiro", "idEstrangeiro"),
        ],
        compute="_compute_cte_data",
        compute_sudo=True,
        string="CNPJ/CPF/idEstrangeiro",
    )

    cte40_choice_rem = fields.Selection(
        selection=[
            ("cte40_CNPJ", "CNPJ"),
            ("cte40_CPF", "CPF"),
            ("cte40_idEstrangeiro", "idEstrangeiro"),
        ],
        compute="_compute_cte_data",
        compute_sudo=True,
        string="CNPJ/CPF/idEstrangeiro",
    )

    cte40_choice_receb = fields.Selection(
        selection=[
            ("cte40_CNPJ", "CNPJ"),
            ("cte40_CPF", "CPF"),
            ("cte40_idEstrangeiro", "idEstrangeiro"),
        ],
        compute="_compute_cte_data",
        compute_sudo=True,
        string="CNPJ/CPF/idEstrangeiro",
    )

    cte40_choice_exped = fields.Selection(
        selection=[
            ("cte40_CNPJ", "CNPJ"),
            ("cte40_CPF", "CPF"),
            ("cte40_idEstrangeiro", "idEstrangeiro"),
        ],
        compute="_compute_cte_data",
        compute_sudo=True,
        string="CNPJ/CPF/idEstrangeiro",
    )

    # cte.40.transporta
    cte40_choice_transporta = fields.Selection(
        selection=[
            ("cte40_CNPJ", "CNPJ"),
            ("cte40_CPF", "CPF"),
        ],
        string="CNPJ or CPF",
        compute="_compute_cte_data",
        compute_sudo=True,
    )

    def _compute_cte40_xEnder(self):
        for rec in self:
            # Campos do endereço são separados no Emitente e Destinatario
            # porém no caso da Transportadadora o campo do endereço é maior
            # porém sem os detalhes como complemento e bairro, mas
            # operacionalmente são importantes, por isso caso existam o
            # Complemento e o Bairro é melhor agrega-los.
            # campo street retorna "street_name, street_number"
            endereco = rec.street
            if rec.street2:
                endereco += " - " + rec.street2
            if rec.district:
                endereco += " - " + rec.district

            rec.cte40_xEnder = endereco

    def _compute_cte40_enderToma(self):
        for rec in self:
            rec.cte40_enderToma = rec.id

    def _compute_cte40_enderDest(self):
        for rec in self:
            rec.cte40_enderDest = rec.id

    def _compute_cte40_enderReme(self):
        for rec in self:
            rec.cte40_enderReme = rec.id

    def _compute_cte40_enderReceb(self):
        for rec in self:
            rec.cte40_enderReceb = rec.id

    def _compute_cte40_enderExped(self):
        for rec in self:
            rec.cte40_enderExped = rec.id

    def _compute_cte40_enderFerro(self):
        for rec in self:
            rec.cte40_enderFerro = rec.id

    @api.depends("company_type", "vat", "country_id")
    def _compute_cte_stored_data(self):
        """Compute stored CT-e CNPJ/CPF fields."""
        for rec in self:
            cnpj_cpf = rec.cnpj_cpf_stripped
            if cnpj_cpf:
                if rec.country_id.code != "BR":
                    rec.cte40_CNPJ = ""
                    rec.cte40_CPF = ""
                elif rec.is_company:
                    rec.cte40_CNPJ = cnpj_cpf
                    rec.cte40_CPF = None
                else:
                    rec.cte40_CPF = cnpj_cpf
                    rec.cte40_CNPJ = None
            else:
                rec.cte40_CNPJ = ""
                rec.cte40_CPF = ""

    @api.depends("company_type", "l10n_br_ie_code", "vat", "country_id")
    def _compute_cte_data(self):
        """Set schema data which are not just related fields"""
        for rec in self:
            cnpj_cpf = rec.cnpj_cpf_stripped
            if cnpj_cpf:
                if rec.country_id.code != "BR":
                    rec.cte40_choice_toma = "cte40_idEstrangeiro"
                    rec.cte40_choice_dest = "cte40_idEstrangeiro"
                    rec.cte40_choice_rem = "cte40_idEstrangeiro"
                    rec.cte40_choice_receb = "cte40_idEstrangeiro"
                    rec.cte40_choice_exped = "cte40_idEstrangeiro"
                    rec.cte40_choice_tlocal = False
                elif rec.is_company:
                    rec.cte40_choice_tlocal = "cte40_CNPJ"
                    rec.cte40_choice_toma = "cte40_CNPJ"
                    rec.cte40_choice_emit = "cte40_CNPJ"
                    rec.cte40_choice_dest = "cte40_CNPJ"
                    rec.cte40_choice_rem = "cte40_CNPJ"
                    rec.cte40_choice_receb = "cte40_CNPJ"
                    rec.cte40_choice_exped = "cte40_CNPJ"
                    rec.cte40_choice_transporta = "cte40_CNPJ"
                else:
                    rec.cte40_choice_tlocal = "cte40_CPF"
                    rec.cte40_choice_toma = "cte40_CPF"
                    rec.cte40_choice_emit = "cte40_CPF"
                    rec.cte40_choice_dest = "cte40_CPF"
                    rec.cte40_choice_rem = "cte40_CPF"
                    rec.cte40_choice_receb = "cte40_CPF"
                    rec.cte40_choice_exped = "cte40_CPF"
                    rec.cte40_choice_transporta = "cte40_CPF"
            else:
                rec.cte40_choice_tlocal = False
                rec.cte40_choice_toma = False
                rec.cte40_choice_emit = False
                rec.cte40_choice_dest = False
                rec.cte40_choice_rem = False
                rec.cte40_choice_receb = False
                rec.cte40_choice_exped = False
                rec.cte40_choice_transporta = False

            if rec.l10n_br_ie_code:
                rec.cte40_IE = punctuation_rm(rec.l10n_br_ie_code)
            else:
                rec.cte40_IE = None

            rec.cte40_CEP = punctuation_rm(rec.zip)
            rec.cte40_fone = punctuation_rm(rec.phone or "").replace(" ", "")

    def _inverse_cte40_CNPJ(self):
        for rec in self:
            if rec.cte40_CNPJ:
                rec.is_company = True
                rec.cte40_choice_tlocal = "cte40_CPF"
                rec.cte40_choice_emit = "cte40_CPF"
                if rec.country_id.code != "BR":
                    rec.cte40_choice_toma = "cte40_idEstrangeiro"
                    rec.cte40_choice_dest = "cte40_idEstrangeiro"
                    rec.cte40_choice_rem = "cte40_idEstrangeiro"
                    rec.cte40_choice_receb = "cte40_idEstrangeiro"
                    rec.cte40_choice_exped = "cte40_idEstrangeiro"
                else:
                    rec.cte40_choice_toma = "cte40_CNPJ"
                    rec.cte40_choice_dest = "cte40_CNPJ"
                    rec.cte40_choice_rem = "cte40_CNPJ"
                    rec.cte40_choice_receb = "cte40_CNPJ"
                    rec.cte40_choice_exped = "cte40_CNPJ"
                rec.cte40_choice_toma = "cte40_CPF"
                rec.cte40_choice_dest = "cte40_CPF"
                rec.cte40_choice_rem = "cte40_CPF"
                rec.cte40_choice_receb = "cte40_CPF"
                rec.cte40_choice_exped = "cte40_CPF"
                rec.cte40_choice_transporta = "cte40_CPF"
                rec.vat = cnpj_cpf.formata(str(rec.cte40_CNPJ))

    def _inverse_cte40_CPF(self):
        for rec in self:
            if rec.cte40_CPF:
                rec.is_company = False
                rec.cte40_choice_tlocal = "cte40_CNPJ"
                rec.cte40_choice_emit = "cte40_CNPJ"
                if rec.country_id.code != "BR":
                    rec.cte40_choice_toma = "cte40_idEstrangeiro"
                    rec.cte40_choice_dest = "cte40_idEstrangeiro"
                    rec.cte40_choice_rem = "cte40_idEstrangeiro"
                    rec.cte40_choice_receb = "cte40_idEstrangeiro"
                    rec.cte40_choice_exped = "cte40_idEstrangeiro"
                else:
                    rec.cte40_choice_toma = "cte40_CPF"
                    rec.cte40_choice_dest = "cte40_CPF"
                    rec.cte40_choice_rem = "cte40_CPF"
                    rec.cte40_choice_receb = "cte40_CPF"
                    rec.cte40_choice_exped = "cte40_CPF"
                rec.cte40_choice_transporta = "cte40_CNPJ"
                rec.vat = cnpj_cpf.formata(str(rec.cte40_CPF))

    def _inverse_cte40_IE(self):
        for rec in self:
            if rec.cte40_IE:
                rec.l10n_br_ie_code = str(rec.cte40_IE)

    def _inverse_cte40_CEP(self):
        for rec in self:
            if rec.cte40_CEP:
                country_code = rec.country_id.code if rec.country_id else "BR"
                rec.zip = format_zipcode(rec.cte40_CEP, country_code)

    def _inverse_cte40_fone(self):
        for rec in self:
            if rec.cte40_fone:
                rec.phone = rec.cte40_fone

    @api.model
    def match_or_create_m2o(self, rec_dict, parent_dict, model=None):
        if model is not None and model != self:
            return False

        if parent_dict.get("cte40_CNPJ", False):
            rec_dict["vat"] = parent_dict["cte40_CNPJ"]

        if rec_dict.get("cte40_CNPJ", False):
            rec_dict["vat"] = rec_dict["cte40_CNPJ"]

        if rec_dict.get("vat", False):
            domain_cnpj = [
                "|",
                ("cnpj_cpf_stripped", "=", rec_dict["vat"]),
                ("vat", "=", cnpj_cpf.formata(rec_dict["vat"])),
            ]
            match = self.search(domain_cnpj, limit=1)
            if match:
                return match.id

        vals = self._prepare_import_dict(
            rec_dict, model=model, parent_dict=parent_dict, defaults_model=model
        )
        if not self.env["spec.mixin"]._spec_import_can_create(self):
            return self.env["spec.mixin"]._spec_import_forbidden(self, rec_dict)
        if self._context.get("dry_run", False):
            rec_id = self.new(vals).id
        else:
            rec_id = self.with_context(parent_dict=parent_dict).create(vals).id
        return rec_id

    def _export_value_cte40_xNome(self, class_obj, member_spec, export_value=None):
        # a CT-e issued in homologation declares a generic recipient name
        if (
            class_obj._name
            in ["cte.40.tcte_rem", "cte.40.tcte_dest", "cte.40.exped", "cte.40.receb"]
            and self.env.context.get("tpAmb") == "2"
        ):
            return "CTE EMITIDO EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
        return None

    def _export_value_cte40_CNPJ(self, class_obj, member_spec, export_value=None):
        return self._cte_export_cnpj_cpf("cte40_CNPJ")

    def _export_value_cte40_CPF(self, class_obj, member_spec, export_value=None):
        return self._cte_export_cnpj_cpf("cte40_CPF")

    def _cte_export_cnpj_cpf(self, xsd_field):
        # when the partner has no CNPJ/CPF and has a parent_id, the CNPJ/CPF
        # of the parent is exported instead: it matters for the delivery
        # and pickup addresses
        if not self.cnpj_cpf_stripped and self.parent_id:
            cnpj_cpf = self.parent_id.cnpj_cpf_stripped
        else:
            cnpj_cpf = self.cnpj_cpf_stripped

        if xsd_field == self.cte40_choice_tlocal:
            return cnpj_cpf
        return None

    def _export_value_cte40_xBairro(self, class_obj, member_spec, export_value=None):
        if self.country_id.code != "BR":
            return "EX"
        return None

    def _export_value_cte40_xMun(self, class_obj, member_spec, export_value=None):
        if self.country_id.code != "BR":
            return "EXTERIOR"
        return None

    def _export_value_cte40_cMun(self, class_obj, member_spec, export_value=None):
        if self.country_id.code != "BR":
            return "9999999"
        return None

    def _export_value_cte40_UF(self, class_obj, member_spec, export_value=None):
        if self.country_id.code != "BR":
            return "EX"
        return None

    def _export_value_cte40_idEstrangeiro(
        self, class_obj, member_spec, export_value=None
    ):
        if self.country_id.code != "BR":
            return self.vat or self.l10n_br_rg_code or "EXTERIOR"
        return None

    ##########################
    # NF-e tag: enderXXX
    # Compute Methods
    ##########################

    @api.depends(
        "street_name",
        "street_number",
        "street2",
        "district",
        "city_id",
        "state_id",
        "country_id",
    )
    def _compute_cte40_ender(self):
        for rec in self:
            rec.cte40_xLgr = rec.street_name
            rec.cte40_nro = rec.street_number
            rec.cte40_xCpl = rec.street2
            rec.cte40_xBairro = rec.district
            rec.cte40_cMun = rec.city_id.ibge_code
            rec.cte40_xMun = rec.city_id.name
            rec.cte40_UF = rec.state_id.code
            rec.cte40_cPais = rec.country_id.bc_code
            rec.cte40_xPais = rec.country_id.name.replace("Brazil", "Brasil")

    def _inverse_cte40_ender(self):
        for rec in self:
            if rec.cte40_cMun and rec.cte40_UF:
                city_id = self.env["res.city"].search(
                    [("ibge_code", "=", rec.cte40_cMun)]
                )
                if rec.cte40_cPais:
                    country_id = self.env["res.country"].search(
                        [("bc_code", "=", rec.cte40_cPais)]
                    )
                else:
                    country_id = self.env["res.country"].search([("code", "=", "BR")])

                state_id = self.env["res.country.state"].search(
                    [("code", "=", rec.cte40_UF), ("country_id", "=", country_id.id)]
                )

                rec.street_name = rec.cte40_xLgr
                rec.street_number = rec.cte40_nro
                rec.street2 = rec.cte40_xCpl
                rec.district = rec.cte40_xBairro
                rec.city_id = city_id
                rec.country_id = country_id
                rec.state_id = state_id
