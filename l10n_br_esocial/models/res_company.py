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

    esocial_declarante_ids = fields.One2many(
        "l10n_br_esocial.declarante",
        "company_id",
        string="Quem declara",
        help="Uma família sem linha aqui é declarada pelo próprio Odoo.",
    )

    def _esocial_declarant(self, familia, on_date=None):
        """The third party declaring this family on that date, if any."""
        self.ensure_one()
        on_date = on_date or fields.Date.context_today(self)
        return self.esocial_declarante_ids.filtered(
            lambda record: record.familia == familia
            and record.date_start <= on_date
            and (not record.date_end or record.date_end >= on_date)
        )[:1]
