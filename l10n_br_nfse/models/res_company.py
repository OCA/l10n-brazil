# Copyright 2019 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import fields, models

from ..constants.nfse import (
    FOREIGN_TRADE_MODE,
    NFSE_ENVIRONMENT_DEFAULT,
    NFSE_ENVIRONMENTS,
    OPERATION_NATURE,
    TAXATION_SPECIAL_REGIME,
)


class ResCompany(models.Model):
    _inherit = "res.company"

    provedor_nfse = fields.Selection(
        selection=[],
        string="NFSe Provider",
        default=False,
    )
    cultural_sponsor = fields.Boolean(
        default=False,
    )
    nfse_environment = fields.Selection(
        selection=NFSE_ENVIRONMENTS,
        string="NFSe Environment",
        default=NFSE_ENVIRONMENT_DEFAULT,
    )
    operation_nature = fields.Selection(
        selection=OPERATION_NATURE,
        default="1",
    )
    taxation_special_regime = fields.Selection(
        selection=TAXATION_SPECIAL_REGIME,
        default="1",
    )

    nfse_foreign_trade_mode = fields.Selection(
        selection=FOREIGN_TRADE_MODE,
        string="NFSe Foreign Trade Mode",
        default="1",
        help="Default service mode (mdPrestacao) of the NFS-e of invoices in "
        "foreign currency.",
    )
    nfse_city_logo = fields.Binary(
        string="NFSe City Logo",
    )
    nfse_website = fields.Char(
        string="NFSe Website",
    )
    nfse_ssl_verify = fields.Boolean(
        string="NFSe SSL Verify",
        default=False,
    )
    nfse_use_city_pdf = fields.Boolean(
        string="Use City NFSe PDF",
        default=False,
    )
    city_taxation_code_id = fields.Many2many(
        comodel_name="l10n_br_fiscal.city.taxation.code", string="City Taxation Code"
    )

    def _prepare_company_service(self):
        return {
            "codigo_municipio": int(self.partner_id.city_id.ibge_code) or None,
        }
