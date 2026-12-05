# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com>
# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re

from odoo import _, api, fields
from odoo.exceptions import ValidationError

from odoo.addons.spec_driven_model.models import spec_models

from ..constants.nfse_nacional import (
    PRESTADOR_SELF_EMITTED_EXCLUDED,
    PROVEDOR_NFSE_NACIONAL,
)


class ResCompany(spec_models.SpecModel):
    _name = "res.company"
    _inherit = [
        "res.company",
        "nfse.10.tcinfoprestador",
        "nfse.10.tcregtrib",
    ]

    _nfse10_binding_type = "TcinfoPrestador"

    provedor_nfse = fields.Selection(
        selection_add=[(PROVEDOR_NFSE_NACIONAL, "Sefin Nacional (ADN)")],
    )

    nfse10_CNPJ = fields.Char(related="partner_id.nfse10_CNPJ")
    nfse10_CPF = fields.Char(related="partner_id.nfse10_CPF")
    nfse10_IM = fields.Char(related="l10n_br_im_code")
    nfse10_xNome = fields.Char(related="partner_id.nfse10_xNome")
    nfse10_email = fields.Char(related="partner_id.nfse10_email")
    nfse10_fone = fields.Char(related="partner_id.nfse10_fone")

    nfse10_end = fields.Many2one("res.partner", related="partner_id")

    nfse_nacional_send_im = fields.Boolean(
        string="Send the IM (municipal registration)",
        help="Send the provider municipal registration (prest/IM) in the DPS.\n"
        "Only enable it when the issuer's municipality has complementary "
        "information registered in the CNC NFS-e: otherwise the ADN rejects "
        "the DPS with E0120.",
    )
    nfse_suspension_process = fields.Char(
        string="ISSQN Suspension Process",
        size=30,
        help="Number of the judicial or administrative process that suspends "
        "the ISSQN, declared in the DPS when the ISSQN eligibility of the "
        "service is suspended: 30 digits, without mask.",
    )

    nfse_nacional_concat_lines = fields.Boolean(
        string="Declare all lines in the DPS",
        default=False,
        help="Sum the values of every fiscal line and concatenate their "
        "descriptions in the DPS. Off: the DPS declares only the first line "
        "(legacy behaviour).",
    )

    # Overriding the inherited fields to make them computed
    nfse10_opSimpNac = fields.Selection(compute="_compute_nfse10_reg_trib")
    nfse10_regApTribSN = fields.Selection(compute="_compute_nfse10_reg_trib")
    nfse10_regEspTrib = fields.Selection(compute="_compute_nfse10_reg_trib")

    @api.constrains("nfse_suspension_process")
    def _check_nfse_suspension_process(self):
        for rec in self:
            process = rec.nfse_suspension_process
            # nProcesso is TSNumProcExigSuspensa, [0-9]{30} in the XSD
            if process and not re.fullmatch(r"[0-9]{30}", process):
                raise ValidationError(
                    _("The ISSQN suspension process must have 30 digits.")
                )

    @api.depends("tax_framework")
    def _compute_nfse10_reg_trib(self):
        for rec in self:
            if rec.tax_framework == "4":  # MEI
                rec.nfse10_opSimpNac = "2"
                rec.nfse10_regApTribSN = False
                rec.nfse10_regEspTrib = "0"
            elif rec.tax_framework in ["1", "2"]:  # Simples Nacional
                rec.nfse10_opSimpNac = "3"
                rec.nfse10_regApTribSN = "1"  # Tributos federais e municipal pelo SN
                rec.nfse10_regEspTrib = "0"
            else:
                rec.nfse10_opSimpNac = "1"  # Não optante
                rec.nfse10_regApTribSN = False
                rec.nfse10_regEspTrib = "0"

    def _export_fields_nfse_10_tcinfoprestador(
        self, xsd_fields, class_obj, export_dict
    ):
        """Keep the prestador fields the DPS must not declare out of the DPS.

        The hook is named after the spec class of the group, which is what
        spec_driven_model dispatches on once the group is exported through
        the stacked infDPS of the fiscal document.
        """
        for field_name in PRESTADOR_SELF_EMITTED_EXCLUDED:
            if field_name in xsd_fields:
                xsd_fields.remove(field_name)
        # prest/IM is only accepted by the ADN when the issuer's municipality
        # has complementary information registered in the CNC NFS-e; sending it
        # otherwise is refused with "E0120 - IM do prestador não deve ser
        # informado, pois não existem informações complementares registradas no
        # CNC NFS-e do município emissor informado na DPS". The element is
        # optional in the leiaute (nfelib TcinfoPrestador.IM has no required
        # flag), so it is opt-in per company.
        if not self.nfse_nacional_send_im and "nfse10_IM" in xsd_fields:
            xsd_fields.remove("nfse10_IM")

    def _export_many2one(self, field_name, xsd_required, class_obj=None):
        if field_name == "nfse10_regTrib":
            return self._build_binding(
                class_name=class_obj._fields[field_name].comodel_name
            )
        return super()._export_many2one(field_name, xsd_required, class_obj)
