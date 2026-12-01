# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Who declares each family of events, and for which period.

The employer is always the declarant, but the *operator* is a commercial
decision: an accounting firm or payroll BPO often transmits the payroll family
under the company's CNPJ while the company keeps the tables and the admissions
in its ERP. That split is real (Senior documents exactly it), and it has one
hard failure mode: two systems sending the same event key, or one closing a
movement the other was still filling.

So the module has to know, per family and per period, whether Odoo is allowed to
transmit. Anything not declared here defaults to "Odoo transmits", which is the
honest default for a customer with no bureau.
"""

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

FAMILIES = [
    ("tabelas", "Tabelas (S-1000/1005/1010/1020/1070)"),
    ("vinculos", "Trabalhador: admissão, alteração, desligamento"),
    ("periodicos", "Folha e fechamento (S-1200/1210/1298/1299)"),
    ("sst", "Saúde e segurança do trabalho"),
    ("tsv", "Sem vínculo de emprego (TSVE)"),
    ("processos", "Processos trabalhistas"),
    ("beneficiarios", "Beneficiários de entes públicos"),
    ("retorno", "Retorno e totalizadores (S-5001 a S-5503)"),
    ("outros", "Demais eventos"),
]

# The RFB procurement profiles decide what the third party may actually send:
# the "Especial" one is the only one that carries S-1298/S-1299, so it is the
# one that owns the closure of the movement.
PROCURACOES = [
    ("rotinas", "Rotinas trabalhistas"),
    ("sst", "Saúde e segurança do trabalho"),
    ("desligamento", "Desligamento"),
    ("especial", "Especial (inclui reabertura e fechamento)"),
]


class EsocialDeclarante(models.Model):
    _name = "l10n_br_esocial.declarante"
    _description = "Quem declara cada família de eventos"
    _order = "company_id, familia, date_start desc"

    company_id = fields.Many2one(
        "res.company", string="Empresa", required=True, index=True, ondelete="cascade"
    )
    familia = fields.Selection(FAMILIES, string="Família", required=True)
    tipo = fields.Selection(
        selection=[
            ("interno", "Pelo Odoo"),
            ("externo", "Por terceiro"),
        ],
        string="Declarante",
        required=True,
        default="interno",
    )
    partner_id = fields.Many2one(
        "res.partner",
        string="Terceiro",
        help="Contabilidade, BPO de folha ou fornecedor de SST que transmite "
        "esta família em nome da empresa.",
    )
    procuracao = fields.Selection(
        PROCURACOES,
        string="Perfil da procuração",
        help="Perfil outorgado no e-CAC. Só o perfil Especial permite "
        "reabrir (S-1298) e fechar (S-1299) o movimento.",
    )
    date_start = fields.Date(
        string="A partir de",
        required=True,
        # first day of the month: a delegation configured today covers the
        # competência being closed, which is what the user means when saving
        default=lambda self: fields.Date.context_today(self).replace(day=1),
        help="Uma mudança de declarante no meio do ano é uma linha nova com "
        "data, não uma edição da linha anterior.",
    )
    date_end = fields.Date(string="Até")
    note = fields.Char(string="Observação")

    _sql_constraints = [
        (
            "date_range",
            "CHECK (date_end IS NULL OR date_end >= date_start)",
            "A data final não pode ser anterior à inicial.",
        ),
    ]

    @api.constrains("company_id", "familia", "date_start", "date_end")
    def _check_no_overlap(self):
        for record in self:
            for other in self._overlapping():
                raise ValidationError(
                    _(
                        "A família %(familia)s de %(company)s já tem um declarante "
                        "vigente nesse período (linha de %(other)s). Encerre o "
                        "período anterior antes de abrir outro.",
                        familia=record.familia,
                        company=record.company_id.display_name,
                        other=other.date_start,
                    )
                )

    def _overlapping(self):
        """The other rows of the same family whose period touches this one.

        An empty ``date_end`` means "still in force", so it overlaps anything
        that starts after it.
        """
        self.ensure_one()
        others = self.search(
            [
                ("company_id", "=", self.company_id.id),
                ("familia", "=", self.familia),
                ("id", "!=", self.id),
            ]
        )
        return others.filtered(
            lambda other: not (
                (self.date_end and other.date_start > self.date_end)
                or (other.date_end and self.date_start > other.date_end)
            )
        )

    @api.depends("familia", "tipo", "partner_id", "company_id")
    def _compute_display_name(self):
        labels = dict(FAMILIES)
        for record in self:
            name = labels.get(record.familia, record.familia)
            if record.tipo == "externo":
                name = f"{name} — {record.partner_id.name or _('terceiro')}"
            else:
                name = f"{name} — Odoo"
            record.display_name = name
