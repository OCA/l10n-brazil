# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models


class CorreiosService(models.Model):
    _name = "correios.service"
    _description = "Correios Service (contract)"
    _order = "codigo"

    codigo = fields.Char(string="Code", required=True, index=True)
    descricao = fields.Char(string="Description")
    segmento = fields.Char(string="Segment")
    contrato = fields.Char(string="Contract")
    cartao = fields.Char(string="Posting Card", index=True)
    company_id = fields.Many2one(
        comodel_name="res.company",
        default=lambda self: self.env.company,
        index=True,
    )
    name = fields.Char(compute="_compute_name", store=True)

    _sql_constraints = [
        (
            "codigo_cartao_company_uniq",
            "unique(codigo, cartao, company_id)",
            "Service already registered for this posting card.",
        )
    ]

    @api.depends("codigo", "descricao")
    def _compute_name(self):
        for rec in self:
            rec.name = "{} - {}".format(rec.codigo or "", rec.descricao or "")
