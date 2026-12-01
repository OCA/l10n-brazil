# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The totalizers eSocial computes and returns to the declarant.

S-5001 to S-5503 are not events the employer transmits: the Manual de Orientação
says "não aplicável ao declarante", and the totalizer arrives inside the return
of the event that generated it (``<tot tipo="S-5001">`` in the return of the
S-1200, S-1210, S-1298, S-1299, S-2299 or S-2399), or in the file downloaded
from the eSocial Download screen.

So they are stored as what they are — a received document kept for
reconciliation — instead of generated transmissible models. That is also why
this module has one table instead of the 157 the generated leiautes would
materialize.
"""

from odoo import _, api, fields, models

TOTALIZADORES = [
    ("S-5001", "S-5001 Contribuições sociais por trabalhador"),
    ("S-5002", "S-5002 IRRF do beneficiário"),
    ("S-5003", "S-5003 Bases do FGTS"),
    ("S-5011", "S-5011 Contribuições sociais consolidadas"),
    ("S-5012", "S-5012 IRRF consolidado"),
    ("S-5013", "S-5013 FGTS consolidado"),
    ("S-5501", "S-5501 Tributos de processo trabalhista"),
    ("S-5503", "S-5503 FGTS de processo trabalhista"),
]


class EsocialTotalizador(models.Model):
    _name = "l10n_br_esocial.totalizador"
    _description = "Totalizador devolvido pelo eSocial"
    _order = "per_apur desc, tipo"
    _rec_name = "name"

    name = fields.Char(compute="_compute_name", store=True)
    company_id = fields.Many2one(
        "res.company", required=True, index=True, ondelete="cascade"
    )
    lote_id = fields.Many2one(
        "l10n_br_esocial.lote", string="Lote", index=True, ondelete="cascade"
    )
    tipo = fields.Selection(TOTALIZADORES, required=True, index=True)
    per_apur = fields.Char(string="Competência", index=True)
    nr_recibo = fields.Char(string="Recibo do evento")
    tp_insc = fields.Char(string="Tipo de inscrição")
    nr_insc = fields.Char(string="Inscrição")
    # the fragment as received: it is the only faithful copy of what the
    # environment computed, and the leiaute of a totalizer changes with the NT
    payload = fields.Text(string="Fragmento recebido")
    total = fields.Float(
        string="Valor total",
        help="Soma dos valores monetários do fragmento, para uma conferência "
        "rápida. O detalhe está no fragmento.",
    )
    return_at = fields.Datetime(string="Recebido em")

    @api.depends("tipo", "per_apur", "company_id")
    def _compute_name(self):
        labels = dict(TOTALIZADORES)
        for record in self:
            label = labels.get(record.tipo, record.tipo)
            record.name = f"{label} — {record.per_apur}" if record.per_apur else label

    def action_open_payload(self):
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("Fragmento recebido"),
            "res_model": "l10n_br_esocial.totalizador",
            "res_id": self.id,
            "view_mode": "form",
            "target": "new",
        }
