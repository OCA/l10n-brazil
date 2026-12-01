# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class ResCompany(models.Model):
    _inherit = "res.company"

    esocial_pfx = fields.Binary(
        string="Certificado eSocial (PFX A1)",
        attachment=True,
        groups="base.group_system",
        help="A1 certificate used to sign the eSocial events and to open the "
        "mutual TLS connection to the web service. Usually the same e-CNPJ "
        "certificate as the fiscal documents.",
    )
    esocial_pfx_password = fields.Char(
        string="Senha do certificado eSocial", groups="base.group_system"
    )
    esocial_tp_insc = fields.Selection(
        selection=[("1", "CNPJ"), ("2", "CPF")],
        string="Tipo de inscrição eSocial",
        default="1",
        required=True,
    )
    esocial_environment = fields.Selection(
        selection=[("restrita", "Produção restrita"), ("producao", "Produção")],
        string="Ambiente eSocial",
        default="restrita",
        required=True,
        help="Events must be accepted in the restricted (homologation) "
        "environment before production.",
    )
