# Copyright 2019 Akretion (Raphaël Valyi <raphael.valyi@akretion.com>)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl.html).

from erpbrasil.base.misc import format_zipcode, punctuation_rm

from odoo import api, fields

from odoo.addons.spec_driven_model.models import spec_models


class ResPartner(spec_models.SpecModel):
    _name = "res.partner"
    _inherit = [
        "res.partner",
        "nfe.40.tendereco",
        "nfe.40.tlocal",
        "nfe.40.dest",
        "nfe.40.tenderemi",
        "nfe.40.tinfresptec",
        "nfe.40.transporta",
    ]
    _nfe_search_keys = ["cnpj_cpf_stripped", "nfe40_xNome"]

    @api.model
    def _prepare_import_dict(
        self, values, model=None, parent_dict=None, defaults_model=None
    ):
        values = super()._prepare_import_dict(
            values, model, parent_dict, defaults_model
        )
        if not values.get("name"):
            if values.get("legal_name"):
                values["name"] = values["legal_name"]
            elif values.get("nfe40_CPF"):  # autXML for instance
                values["name"] = f"contato CPF {values['nfe40_CPF']}"
            elif values.get("nfe40_CNPJ"):
                values["name"] = f"contato CNPJ {values['nfe40_CNPJ']}"
        return values

    # nfe.40.tlocal / nfe.40.enderEmit / 'nfe.40.enderDest
    nfe40_CNPJ = fields.Char(
        compute="_compute_nfe_data",
        inverse="_inverse_nfe40_CNPJ",
        compute_sudo=True,
    )
    nfe40_CPF = fields.Char(
        compute="_compute_nfe_data",
        inverse="_inverse_nfe40_CPF",
        compute_sudo=True,
    )
    nfe40_xLgr = fields.Char(
        readonly=True,
        compute="_compute_nfe40_ender",
        inverse="_inverse_nfe40_ender",
        compute_sudo=True,
    )
    nfe40_nro = fields.Char(
        readonly=True,
        compute="_compute_nfe40_ender",
        inverse="_inverse_nfe40_ender",
        compute_sudo=True,
    )
    nfe40_xCpl = fields.Char(
        readonly=True,
        compute="_compute_nfe40_ender",
        inverse="_inverse_nfe40_ender",
        compute_sudo=True,
    )
    nfe40_xBairro = fields.Char(
        readonly=True,
        compute="_compute_nfe40_ender",
        inverse="_inverse_nfe40_ender",
        compute_sudo=True,
    )
    nfe40_cMun = fields.Char(
        readonly=True,
        compute="_compute_nfe40_ender",
        inverse="_inverse_nfe40_ender",
        compute_sudo=True,
    )
    nfe40_xMun = fields.Char(
        readonly=True,
        compute="_compute_nfe40_ender",
        inverse="_inverse_nfe40_ender",
        compute_sudo=True,
    )
    # Char overriding Selection:
    nfe40_UF = fields.Char(
        compute="_compute_nfe40_ender",
        inverse="_inverse_nfe40_ender",
        compute_sudo=True,
    )

    # Emit
    nfe40_choice_emit = fields.Selection(
        selection=[("nfe40_CNPJ", "CNPJ"), ("nfe40_CPF", "CPF")],
        string="CNPJ/CPF do Emitente",
        compute="_compute_nfe_data",
        compute_sudo=True,
    )

    # nfe.40.tendereco
    nfe40_CEP = fields.Char(
        compute="_compute_nfe_data", inverse="_inverse_nfe40_CEP", compute_sudo=True
    )
    nfe40_cPais = fields.Char(
        compute="_compute_nfe40_ender",
        inverse="_inverse_nfe40_ender",
        compute_sudo=True,
    )
    nfe40_xPais = fields.Char(
        compute="_compute_nfe40_ender",
        inverse="_inverse_nfe40_ender",
        compute_sudo=True,
    )
    nfe40_fone = fields.Char(
        compute="_compute_nfe_data", inverse="_inverse_nfe40_fone", compute_sudo=True
    )

    # nfe.40.dest
    nfe40_xNome = fields.Char(related="legal_name")
    nfe40_xFant = fields.Char(related="name", string="Nome Fantasia")
    nfe40_enderDest = fields.Many2one(
        comodel_name="res.partner", compute="_compute_nfe40_enderDest"
    )
    nfe40_indIEDest = fields.Selection(related="ind_ie_dest")
    nfe40_IE = fields.Char(
        compute="_compute_nfe_data",
        inverse="_inverse_nfe40_IE",
        compute_sudo=True,
    )
    nfe40_ISUF = fields.Char(related="l10n_br_isuf_code")
    nfe40_email = fields.Char(related="email")
    nfe40_xEnder = fields.Char(compute="_compute_nfe40_xEnder")

    # nfe.40.infresptec
    nfe40_xContato = fields.Char(related="legal_name")

    nfe40_choice_tlocal = fields.Selection(
        selection=[("nfe40_CNPJ", "CNPJ"), ("nfe40_CPF", "CPF")],
        string="CNPJ/CPF do Parceiro",
        compute="_compute_nfe_data",
        compute_sudo=True,
    )

    nfe40_choice_dest = fields.Selection(
        selection=[
            ("nfe40_CNPJ", "CNPJ"),
            ("nfe40_CPF", "CPF"),
            ("nfe40_idEstrangeiro", "idEstrangeiro"),
        ],
        compute="_compute_nfe_data",
        compute_sudo=True,
        string="CNPJ/CPF/idEstrangeiro",
    )

    # nfe.40.transporta
    nfe40_choice_transporta = fields.Selection(
        selection=[
            ("nfe40_CNPJ", "CNPJ"),
            ("nfe40_CPF", "CPF"),
        ],
        string="CNPJ or CPF",
        compute="_compute_nfe_data",
        compute_sudo=True,
    )

    is_anonymous_consumer = fields.Boolean(
        help="Indicates that the partner is an anonymous consumer",
    )

    def _compute_nfe40_xEnder(self):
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

            rec.nfe40_xEnder = endereco

    def _compute_nfe40_enderDest(self):
        for rec in self:
            rec.nfe40_enderDest = rec.id

    @api.depends("is_company", "l10n_br_ie_code", "vat", "country_id")
    def _compute_nfe_data(self):
        """Set schema data which are not just related fields"""
        for rec in self:
            if rec.cnpj_cpf_stripped:
                if rec.country_id.code != "BR":
                    rec.nfe40_choice_dest = "nfe40_idEstrangeiro"
                    rec.nfe40_choice_tlocal = False
                elif rec.is_company:
                    rec.nfe40_choice_tlocal = "nfe40_CNPJ"
                    rec.nfe40_choice_emit = "nfe40_CNPJ"
                    rec.nfe40_choice_dest = "nfe40_CNPJ"
                    rec.nfe40_choice_transporta = "nfe40_CNPJ"
                    rec.nfe40_CNPJ = rec.cnpj_cpf_stripped
                    rec.nfe40_CPF = None
                else:
                    rec.nfe40_choice_tlocal = "nfe40_CPF"
                    rec.nfe40_choice_emit = "nfe40_CPF"
                    rec.nfe40_choice_dest = "nfe40_CPF"
                    rec.nfe40_choice_transporta = "nfe40_CPF"
                    rec.nfe40_CPF = rec.cnpj_cpf_stripped
                    rec.nfe40_CNPJ = None
            else:
                rec.nfe40_choice_tlocal = False
                rec.nfe40_choice_emit = False
                rec.nfe40_choice_dest = False
                rec.nfe40_choice_transporta = False
                rec.nfe40_CNPJ = ""
                rec.nfe40_CPF = ""

            if rec.l10n_br_ie_code:
                rec.nfe40_IE = punctuation_rm(rec.l10n_br_ie_code)
            else:
                rec.nfe40_IE = None

            if rec.country_id.code != "BR":
                rec.nfe40_CEP = None
            else:
                rec.nfe40_CEP = punctuation_rm(rec.zip)

            rec.nfe40_fone = punctuation_rm(rec.phone or "").replace(" ", "")

    def _inverse_nfe40_CNPJ(self):
        for rec in self:
            if rec.nfe40_CNPJ:
                rec.is_company = True
                rec.nfe40_choice_tlocal = "nfe40_CPF"
                rec.nfe40_choice_emit = "nfe40_CPF"
                if rec.country_id.code != "BR":
                    rec.nfe40_choice_dest = "nfe40_idEstrangeiro"
                else:
                    rec.nfe40_choice_dest = "nfe40_CNPJ"
                rec.nfe40_choice_dest = "nfe40_CPF"
                rec.nfe40_choice_transporta = "nfe40_CPF"
                rec.vat = punctuation_rm(str(rec.nfe40_CNPJ))

    def _inverse_nfe40_CPF(self):
        for rec in self:
            if rec.nfe40_CPF:
                rec.is_company = False
                rec.nfe40_choice_tlocal = "nfe40_CNPJ"
                rec.nfe40_choice_emit = "nfe40_CNPJ"
                if rec.country_id.code != "BR":
                    rec.nfe40_choice_dest = "nfe40_idEstrangeiro"
                else:
                    rec.nfe40_choice_dest = "nfe40_CPF"
                rec.nfe40_choice_transporta = "nfe40_CNPJ"
                rec.vat = punctuation_rm(str(rec.nfe40_CPF))

    def _inverse_nfe40_IE(self):
        for rec in self:
            if rec.nfe40_IE:
                rec.l10n_br_ie_code = str(rec.nfe40_IE)

    def _inverse_nfe40_CEP(self):
        for rec in self:
            if rec.nfe40_CEP:
                country_code = rec.country_id.code if rec.country_id else "BR"
                rec.zip = format_zipcode(rec.nfe40_CEP, country_code)

    def _inverse_nfe40_fone(self):
        for rec in self:
            if rec.nfe40_fone:
                rec.phone = rec.nfe40_fone

    @api.model
    def match_or_create_m2o(self, rec_dict, parent_dict, model=None):
        spec_schema = self.env.context.get("spec_schema")
        if spec_schema and spec_schema != "nfe":
            # the CNPJ/CPF first matching below is NF-e specific: other schemas
            # keep the generic spec_driven_model matching (by name, etc.),
            # otherwise a partner without CNPJ/CPF is never matched and a
            # duplicate is created on every import
            return super().match_or_create_m2o(rec_dict, parent_dict, model=model)
        if model is not None and model != self:
            return False

        if parent_dict.get("nfe40_CNPJ", False):
            rec_dict["cnpj_cpf"] = parent_dict["nfe40_CNPJ"]

        cnpj_cpf = rec_dict.get("nfe40_CNPJ") or rec_dict.get("nfe40_CPF")
        if cnpj_cpf:
            rec_dict["cnpj_cpf"] = cnpj_cpf

        # The emitente's tax regime (CRT) is written after create/match: the
        # fiscal_profile_id inverse would otherwise reset tax_framework to the
        # profile's default during create.
        tax_framework = rec_dict.pop("tax_framework", None)

        if rec_dict.get("cnpj_cpf", False):
            cnpj_cpf_stripped = punctuation_rm(str(rec_dict["cnpj_cpf"]))
            domain_cnpj = [
                "|",
                ("cnpj_cpf_stripped", "=", cnpj_cpf_stripped),
                ("vat", "=", cnpj_cpf_stripped),
            ]
            match = self.search(domain_cnpj, limit=1)
            if match:
                if (
                    not self.env.context.get("dry_run")
                    and tax_framework
                    and match.tax_framework != tax_framework
                ):
                    # logged in the partner chatter (tax_framework is tracked)
                    # and historicized in SPED.
                    match.tax_framework = tax_framework
                return match.id

        vals = self._prepare_import_dict(
            rec_dict, model=model, parent_dict=parent_dict, defaults_model=model
        )
        if (
            self.env.context.get("spec_schema") == "nfe"
            and not vals.get("name")
            and vals.get("type", "contact") == "contact"
        ):
            # Optional groups such as transp/transporta may come with neither
            # name nor CNPJ/CPF (e.g. only <UF>): there is nothing to register
            # and creating it would violate res_partner_check_name.
            # Only for the NF-e: here a missing name means no xNome, CNPJ or
            # CPF (see _prepare_import_dict), but other schemas also import
            # partners through this method, and an NFS-e taker never gets a
            # name at this point (its xNome is not mapped to name).
            return False
        if not self.env["spec.mixin"]._spec_import_can_create(self):
            return self.env["spec.mixin"]._spec_import_forbidden(self, rec_dict)
        if self.env.context.get("dry_run", False):
            rec_id = self.new(vals).id
        else:
            rec = self.with_context(parent_dict=parent_dict).create(vals)
            if tax_framework and rec.tax_framework != tax_framework:
                rec.tax_framework = tax_framework
            rec_id = rec.id
        return rec_id

    def _export_value_nfe40_xNome(self, class_obj, member_spec, export_value=None):
        # Se a NF-e é emitida em homologação altera o nome do destinatário
        if class_obj._name == "nfe.40.dest" and self.env.context.get("tpAmb") == "2":
            return "NF-E EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
        return None

    def _export_value_nfe40_CNPJ(self, class_obj, member_spec, export_value=None):
        return self._nfe_export_cnpj_cpf("nfe40_CNPJ", class_obj)

    def _export_value_nfe40_CPF(self, class_obj, member_spec, export_value=None):
        return self._nfe_export_cnpj_cpf("nfe40_CPF", class_obj)

    def _nfe_export_cnpj_cpf(self, xsd_field, class_obj):
        # when the partner has no CNPJ/CPF and has a parent_id, the CNPJ/CPF
        # of the parent is exported instead: it matters for the delivery
        # and pickup addresses
        partner = self
        if class_obj._name == "nfe.40.tlocal" and not self.vat and self.parent_id:
            partner = self.parent_id
        if xsd_field == partner.nfe40_choice_tlocal:
            return punctuation_rm(partner.vat)
        return None

    def _export_value_nfe40_xBairro(self, class_obj, member_spec, export_value=None):
        if self.country_id.code != "BR":
            return "EX"
        return None

    def _export_value_nfe40_xMun(self, class_obj, member_spec, export_value=None):
        if self.country_id.code != "BR":
            return "EXTERIOR"
        return None

    def _export_value_nfe40_cMun(self, class_obj, member_spec, export_value=None):
        if self.country_id.code != "BR":
            return "9999999"
        return None

    def _export_value_nfe40_UF(self, class_obj, member_spec, export_value=None):
        if self.country_id.code != "BR":
            return "EX"
        return None

    def _export_value_nfe40_idEstrangeiro(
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
    def _compute_nfe40_ender(self):
        for rec in self:
            if not rec.is_anonymous_consumer:
                rec.nfe40_xLgr = rec.street_name
                rec.nfe40_nro = rec.street_number
                rec.nfe40_xCpl = rec.street2
                rec.nfe40_xBairro = rec.district
                rec.nfe40_cMun = rec.city_id.ibge_code if rec.city_id else None
                rec.nfe40_xMun = rec.city_id.name if rec.city_id else None
                rec.nfe40_UF = rec.state_id.code if rec.state_id else None
                rec.nfe40_cPais = rec.country_id.bc_code if rec.country_id else None
                rec.nfe40_xPais = (
                    rec.country_id.name.replace("Brazil", "Brasil")
                    if rec.country_id
                    else None
                )
            else:
                rec.nfe40_xLgr = None
                rec.nfe40_nro = None
                rec.nfe40_xCpl = None
                rec.nfe40_xBairro = None
                rec.nfe40_cMun = None
                rec.nfe40_xMun = None
                rec.nfe40_UF = None
                rec.nfe40_cPais = None
                rec.nfe40_xPais = None

    def _inverse_nfe40_ender(self):
        for rec in self:
            cPais = rec.nfe40_cPais
            if not cPais and rec.nfe40_UF and rec.nfe40_UF != "EX":
                # cPais is optional in the layout; a Brazilian UF implies Brazil
                cPais = "1058"
            if rec.nfe40_cMun and cPais and rec.nfe40_UF:
                city_id = self.env["res.city"].search(
                    [("ibge_code", "=", rec.nfe40_cMun)]
                )
                country_id = self.env["res.country"].search([("bc_code", "=", cPais)])
                state_id = self.env["res.country.state"].search(
                    [("code", "=", rec.nfe40_UF), ("country_id", "=", country_id.id)]
                )

                rec.street_name = rec.nfe40_xLgr
                rec.street_number = rec.nfe40_nro
                rec.street2 = rec.nfe40_xCpl
                rec.district = rec.nfe40_xBairro
                rec.city_id = city_id
                rec.country_id = country_id
                rec.state_id = state_id
