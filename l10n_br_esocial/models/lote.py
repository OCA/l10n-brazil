# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The eSocial lote: a batch of signed events and its state machine.

eSocial has no per-event transmission: events go in a lote of **one group**
(1 tabela, 2 não periódicos, 3 periódicos) and the gateway answers a protocol,
then per-event receipts when the lote is processed. So the lote is the unit of
work and the event state is a projection of it.

Two deliberate differences with Kmee's implementation: the events keep their own
generated model (one model per event, not a single generic ``evento`` table), so
a lote line is a generic (model, res_id) pair; and the group is *computed* from
the events instead of being typed by the user — a mixed lote is refused before
it reaches the gateway.
"""

import base64
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

# transitions of the lote state machine: nothing else is allowed, so a corrupted
# state cannot silently move on (e.g. "sent" without a protocol).
TRANSITIONS = {
    "draft": {"sent"},
    "sent": {"processing", "done", "error"},
    "processing": {"done", "error"},
    "done": set(),
    "error": {"draft"},
}

GROUP_SELECTION = [
    ("1", "1 - Tabelas"),
    ("2", "2 - Não periódicos"),
    ("3", "3 - Periódicos"),
]


class EsocialLoteLine(models.Model):
    _name = "l10n_br_esocial.lote.line"
    _description = "eSocial event in a lote"
    _order = "id"

    lote_id = fields.Many2one(
        "l10n_br_esocial.lote", required=True, ondelete="cascade", index=True
    )
    model = fields.Char(required=True, readonly=True)
    res_id = fields.Integer(required=True, readonly=True)
    event_code = fields.Char(readonly=True)
    state = fields.Selection(
        [
            ("draft", "Rascunho"),
            ("sent", "Enviado"),
            ("accepted", "Aceito"),
            ("rejected", "Rejeitado"),
            ("duplicated", "Duplicado"),
        ],
        default="draft",
        readonly=True,
    )
    recibo = fields.Char(readonly=True)
    description = fields.Char(readonly=True)
    company_id = fields.Many2one(related="lote_id.company_id", store=True)

    def _get_event(self):
        """The generated event record behind the line."""
        self.ensure_one()
        return self.env[self.model].browse(self.res_id)

    def _apply_result(self, result):
        """Apply a parsed ``EventoResult`` to the line and to its event."""
        self.ensure_one()
        # eSocial answers 2xx when the event was accepted; 3xx is layout,
        # 4xx is a business rule -- neither is retryable.
        accepted = result.cd_resposta.startswith("2")
        self.write(
            {
                "state": "accepted" if accepted else "rejected",
                "recibo": result.recibo or False,
                "description": result.desc_resposta or False,
            }
        )
        event = self._get_event()
        if "esocial_state" in event._fields:
            event.write(
                {
                    "esocial_state": "accepted" if accepted else "rejected",
                    "esocial_last_error": (
                        False if accepted else (result.desc_resposta or False)
                    ),
                }
            )


class EsocialLote(models.Model):
    _name = "l10n_br_esocial.lote"
    _description = "eSocial lote"
    _order = "id desc"
    _inherit = ["mail.thread"]

    name = fields.Char(compute="_compute_name")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    state = fields.Selection(
        [
            ("draft", "Rascunho"),
            ("sent", "Enviado"),
            ("processing", "Processando"),
            ("done", "Concluído"),
            ("error", "Erro"),
        ],
        default="draft",
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
    )
    grupo = fields.Selection(GROUP_SELECTION, readonly=True, copy=False)
    protocolo = fields.Char(readonly=True, copy=False)
    xml = fields.Binary(
        string="Lote assinado", attachment=True, readonly=True, copy=False
    )
    xml_filename = fields.Char(readonly=True, copy=False)
    return_xml = fields.Binary(
        string="Retorno", attachment=True, readonly=True, copy=False
    )
    sent_at = fields.Datetime(readonly=True, copy=False)
    return_at = fields.Datetime(readonly=True, copy=False)
    last_error = fields.Text(readonly=True, copy=False)
    line_ids = fields.One2many("l10n_br_esocial.lote.line", "lote_id", string="Eventos")
    line_count = fields.Integer(compute="_compute_line_count")

    @api.depends("line_ids")
    def _compute_line_count(self):
        for lote in self:
            lote.line_count = len(lote.line_ids)

    @api.depends("create_date", "state")
    def _compute_name(self):
        # not stored on purpose: the id is only known after the insert
        for lote in self:
            date = (lote.create_date or fields.Datetime.now()).strftime("%Y%m%d")
            lote.name = f"LOTE/{date}/{lote.id or 'new'}"

    # ------------------------------------------------------- state machine

    def _set_state(self, new_state):
        """Move the lote to ``new_state`` if the transition is legal."""
        self.ensure_one()
        if new_state == self.state:
            return
        if new_state not in TRANSITIONS.get(self.state, set()):
            raise UserError(
                _(
                    "Illegal eSocial lote transition: %(old)s -> %(new)s "
                    "(allowed: %(allowed)s)",
                    old=self.state,
                    new=new_state,
                    allowed=", ".join(sorted(TRANSITIONS.get(self.state, set())))
                    or _("none"),
                )
            )
        self.state = new_state

    # ------------------------------------------------------------ helpers

    def _event_models(self):
        """Every concrete event model of the module (l10n_br_esocial.event.*)."""
        return [
            model
            for model in self.env.registry.models
            if model.startswith("l10n_br_esocial.event.")
            and not model.endswith(".mixin")
        ]

    def _event_group(self, model):
        from esociallib.comunicacao import lote_group

        code = "S-" + model.rsplit(".", 1)[-1]
        return lote_group(code)

    def _check_declarants(self, lines):
        """Refuse a family a third party declares for this company.

        The employer stays legally responsible, but two systems sending the same
        event key is how a company ends up with a duplicate rejection and a
        movement nobody can close.
        """
        own = {line[2]["model"]: line[2]["res_id"] for line in lines}
        delegated = {}
        for model, res_id in own.items():
            event = self.env[model].browse(res_id)
            declarant = event._esocial_declarant()
            if declarant and declarant.tipo == "externo":
                delegated.setdefault(event._esocial_family(), declarant)
        if delegated:
            details = ", ".join(
                f"{family} ({declarant.partner_id.name or _('terceiro')})"
                for family, declarant in delegated.items()
            )
            raise UserError(
                _(
                    "Estas famílias são declaradas por terceiro e não podem sair "
                    "por este lote: %s. Envie os eventos a quem declara, ou "
                    "encerre a delegação em Configuração > Quem declara.",
                    details,
                )
            )

    def action_add_events(self):
        """Add every signed event of the company that is not in a lote yet."""
        for lote in self:
            if lote.state != "draft":
                raise UserError(_("The lote is not a draft anymore."))
            groups = set()
            lines = []
            for model in lote._event_models():
                group = lote._event_group(model)
                records = lote.env[model].search(
                    [
                        ("esocial_state", "=", "signed"),
                        ("company_id", "=", lote.company_id.id),
                    ]
                )
                # an event already batched (draft or not) must not be batched
                # again: the gateway would see the same Id twice
                batched = set(
                    lote.env["l10n_br_esocial.lote.line"]
                    .search([("model", "=", model)])
                    .mapped("res_id")
                )
                records = records.filtered(
                    lambda r, batched=batched: r.id not in batched
                )
                for record in records:
                    groups.add(group)
                    lines.append(
                        (
                            0,
                            0,
                            {
                                "model": model,
                                "res_id": record.id,
                                "event_code": "S-" + model.rsplit(".", 1)[-1],
                            },
                        )
                    )
            if not lines:
                raise UserError(_("No signed event to add."))
            self._check_declarants(lines)
            if len(groups) > 1 or None in groups:
                raise UserError(
                    _(
                        "A lote carries events of one group only; these events "
                        "belong to groups %s. Sign and batch them separately.",
                        ", ".join(sorted(str(g) for g in groups)),
                    )
                )
            lote.write({"line_ids": lines, "grupo": str(groups.pop())})
        return True

    def _build_xml(self):
        """The signed ``<eSocial>`` envelope of the lote."""
        self.ensure_one()
        from esociallib.comunicacao import lote as build_lote

        events, codes = [], []
        for line in self.line_ids:
            event = line._get_event()
            if not event.esocial_xml:
                raise UserError(
                    _("Event %(name)s has no signed XML.", name=event.display_name)
                )
            events.append(base64.b64decode(event.esocial_xml))
            codes.append(line.event_code)
        company = self.company_id
        # the envelope pattern is \d{11}|\d{14}: l10n_br_base stores "BR123…"
        # and the user may type the formatted CNPJ, both are rejected by the XSD
        raw = getattr(company, "cnpj_cpf", False) or company.vat or ""
        nr_insc = re.sub(r"\D", "", raw or "")
        tp_insc = company.esocial_tp_insc or ("1" if len(nr_insc) == 14 else "2")
        return build_lote(
            events,
            tp_insc,
            nr_insc,
            grupo=int(self.grupo),
            codes=codes,
        )

    # ------------------------------------------------------------ actions

    def action_transmit(self):
        """Send the lote to the restricted environment (or production)."""
        self.ensure_one()
        if self.state != "draft":
            raise UserError(
                _(
                    "This lote is %(state)s: only a draft can be transmitted "
                    "(use another lote for a re-send).",
                    state=self.state,
                )
            )
        if not self.line_ids:
            raise UserError(_("The lote is empty."))
        if not self.company_id.esocial_pfx:
            raise UserError(
                _(
                    "Configure the eSocial A1 certificate (PFX) on the company "
                    "before transmitting."
                )
            )
        import esociallib.transmissao

        payload = self._build_xml()
        from esociallib.comunicacao import validate_lote

        errors = validate_lote(payload)
        if errors:
            raise UserError(_("The lote does not validate: %s", "\n".join(errors)))
        self.write(
            {
                "xml": base64.b64encode(payload),
                "xml_filename": f"{self.name.replace('/', '_')}.xml",
            }
        )
        client = esociallib.transmissao.Transmissao(
            ambiente=self.company_id.esocial_environment or "restrita",
            pkcs12_data=base64.b64decode(self.company_id.esocial_pfx),
            pkcs12_password=self.company_id.esocial_pfx_password or "",
        )
        self._set_state("sent")
        self.write({"sent_at": fields.Datetime.now()})
        result = client.enviar(payload)
        self.write(
            {
                "protocolo": result.protocolo or False,
                "last_error": False if result.accepted else result.desc_resposta,
            }
        )
        self.line_ids.write({"state": "sent"})
        for line in self.line_ids:
            event = line._get_event()
            if "esocial_state" in event._fields:
                event.write({"esocial_state": "sent"})
        if result.accepted:
            self.message_post(body=_("Lote recebido: %s", result.protocolo))
        else:
            self._set_state("error")
        return True

    def action_consult(self):
        """Fetch the processing result and apply the per-event receipts."""
        self.ensure_one()
        if not self.protocolo:
            raise UserError(_("The lote has no protocol yet."))
        if not self.company_id.esocial_pfx:
            raise UserError(_("Configure the eSocial A1 certificate first."))
        import esociallib.transmissao

        client = esociallib.transmissao.Transmissao(
            ambiente=self.company_id.esocial_environment or "restrita",
            pkcs12_data=base64.b64decode(self.company_id.esocial_pfx),
            pkcs12_password=self.company_id.esocial_pfx_password or "",
        )
        if self.state == "sent":
            self._set_state("processing")
        result = client.consultar(self.protocolo)
        self.write(
            {
                "return_xml": base64.b64encode(result.raw or b""),
                "return_at": fields.Datetime.now(),
            }
        )
        by_id = {event.event_id: event for event in result.eventos if event.event_id}
        for line in self.line_ids:
            # the gateway identifies an event by the Id attribute of its payload
            match = by_id.get(line._get_event()._esocial_event_id())
            if match:
                line._apply_result(match)
        if result.eventos:
            pending = [e for e in result.eventos if not e.cd_resposta]
            self._set_state("processing" if pending else "done")
        return True

    def action_reset_draft(self):
        for lote in self:
            lote._set_state("draft")
            lote.write({"protocolo": False, "last_error": False})
            lote.line_ids.write({"state": "draft", "recibo": False})
        return True
