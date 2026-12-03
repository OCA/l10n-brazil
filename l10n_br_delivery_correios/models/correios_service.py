# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models


class CorreiosService(models.Model):
    _name = "correios.service"
    _description = "Correios Service (contract)"
    _order = "codigo"

    codigo = fields.Char(string="Code", required=True, index=True)
    descricao = fields.Char(string="Description")
    servico_adicional_vd = fields.Selection(
        selection=[
            ("019", "Declared Value (SEDEX)"),
            ("064", "Declared Value (PAC)"),
        ],
        string="Declared-Value Additional Service",
        help="Correios additional-service code used to declare the value "
        "(insurance) of this product: 019 for the SEDEX family, 064 for the "
        "PAC family. It must come from the Correios 'serviços adicionais' "
        "table for the product; it is never derived from the product code.",
    )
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
