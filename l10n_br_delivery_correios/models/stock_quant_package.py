# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class StockQuantPackage(models.Model):
    _inherit = "stock.quant.package"

    correios_prepostagem_id = fields.Char(
        string="Correios Pre-posting ID",
        readonly=True,
        copy=False,
    )
    correios_codigo_objeto = fields.Char(
        string="Correios Tracking Code",
        readonly=True,
        copy=False,
    )
