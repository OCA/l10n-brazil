# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Remuneração por competência: the thin S-1200 payload the core owns.

This is **not payroll** and it computes nothing: no salary rule engine, no
payslip lifecycle, no taxes, no FGTS. It stores what a payroll produces and what
the eSocial needs to declare — worker, rubric, quantity, value — plus where the
numbers came from, so that:

* **declarer mode**: a company whose payroll runs in Odoo, or anywhere else, can
  load a competence (here, or through the generic CSV/API import) and emit
  S-1200/S-1210 from this data;
* **audit mode**: the XML a bureau transmitted can be imported (see the import
  wizard) and reconciled against what the employer approved — the received
  totalizers (S-5001/5002) can then actually be explained instead of just
  archived.

The field vocabulary deliberately mirrors ``hr.payslip``/``hr.payslip.line``
(``employee_id``, ``contract_id``, ``date_from``/``date_to``, ``code``,
``quantity``, ``rate``, ``amount``) so the optional ``l10n_br_esocial_payroll``
bridge is a link, not a rewrite: it fills these records from a payslip instead of
re-declaring them, and this module never depends on ``payroll``.
"""

from decimal import Decimal

from odoo import api, fields, models


class EsocialRemuneracao(models.Model):
    _name = "l10n_br_esocial.remuneracao"
    _description = "Remuneração por competência (eSocial S-1200)"
    _order = "per_apur desc, employee_id"
    _inherit = ["mail.thread"]
    _rec_name = "display_name"

    display_name = fields.Char(compute="_compute_display_name")
    company_id = fields.Many2one(
        "res.company", required=True, default=lambda self: self.env.company
    )
    employee_id = fields.Many2one(
        "hr.employee",
        string="Empregado",
        required=True,
        index=True,
        ondelete="restrict",
    )
    contract_id = fields.Many2one(
        "hr.contract",
        string="Contrato",
        index=True,
        ondelete="restrict",
        help="Vínculo ao qual a remuneração se refere (matrícula do S-1200).",
    )
    cpf = fields.Char(related="employee_id.vat", string="CPF", store=False)
    matricula = fields.Char(
        string="Matrícula", help="matricula do S-1200; cai para o contrato."
    )
    # same period vocabulary as hr.payslip
    date_from = fields.Date(string="De", required=True)
    date_to = fields.Date(string="Até", required=True)
    per_apur = fields.Char(
        string="Competência",
        compute="_compute_per_apur",
        store=True,
        index=True,
        help="perApur: AAAA-MM derivado de date_from.",
    )
    state = fields.Selection(
        [
            ("draft", "Rascunho"),
            ("approved", "Aprovada"),
            ("declared", "Declarada"),
            ("imported", "Importada do escritório"),
            ("closed", "Fechada"),
        ],
        default="draft",
        required=True,
        tracking=True,
    )
    source = fields.Selection(
        [
            ("manual", "Manual"),
            ("import", "Importação"),
            ("payroll", "Folha (ponte)"),
        ],
        default="manual",
        required=True,
        readonly=True,
        help="Provenance of the numbers: the bridge writes 'payroll', an XML or "
        "CSV import writes 'import'.",
    )
    source_ref = fields.Char(
        string="Referência de origem",
        help="Recibo/identificador do XML de origem, quando importada.",
    )
    source_xml = fields.Binary(
        string="XML de origem", attachment=True, help="Payload original, imutável."
    )
    # establishment / lotação (ideEstabLot). Defaults come from the company.
    tp_insc = fields.Selection(
        [("1", "CNPJ"), ("2", "CPF")], default="1", required=True
    )
    nr_insc = fields.Char(string="Inscrição do estabelecimento", required=True)
    cod_lotacao = fields.Char(string="Código de lotação", default="1", required=True)
    cod_categ = fields.Char(
        string="Categoria (Tab. 01)",
        default="101",
        required=True,
        help="codCateg do S-1200; 101 = empregado geral (CLT).",
    )
    line_ids = fields.One2many(
        "l10n_br_esocial.remuneracao.line", "remuneracao_id", string="Rubricas"
    )
    total_amount = fields.Monetary(
        compute="_compute_total_amount", store=True, currency_field="currency_id"
    )
    currency_id = fields.Many2one(
        related="company_id.currency_id", store=True, readonly=True
    )
    event_id = fields.Many2one(
        "l10n_br_esocial.event.1200",
        string="Evento S-1200",
        readonly=True,
        copy=False,
        ondelete="set null",
    )

    @api.depends("employee_id", "per_apur")
    def _compute_display_name(self):
        for record in self:
            record.display_name = (
                f"{record.employee_id.name or ''} {record.per_apur or ''}".strip()
                or "Remuneração"
            )

    @api.depends("date_from")
    def _compute_per_apur(self):
        for record in self:
            record.per_apur = (
                record.date_from.strftime("%Y-%m") if record.date_from else False
            )

    @api.depends("line_ids.amount")
    def _compute_total_amount(self):
        for record in self:
            record.total_amount = sum(record.line_ids.mapped("amount"))

    @api.onchange("employee_id")
    def _onchange_employee_id(self):
        for record in self:
            employee = record.employee_id
            contract = getattr(employee, "contract_id", False) or (
                employee.contract_ids[:1]
                if "contract_ids" in employee._fields
                else False
            )
            if contract:
                record.contract_id = contract
                record.matricula = contract.name
            company = record.company_id or self.env.company
            if not record.nr_insc:
                import re

                record.nr_insc = re.sub(r"\D", "", company.vat or "")

    # ---------------------------------------------------------------- binding

    def _s1200_binding(self):
        """The S-1200 dataclass for this competence (no XML, no Odoo record)."""
        import esociallib

        self.ensure_one()
        spec = esociallib.event("S-1200")
        module = __import__(spec.module, fromlist=["Esocial1200"])
        root = module.Esocial1200
        itens = []
        for line in self.line_ids:
            if not line.code:
                continue
            # infoPerApur declares the element as T_itensRemun_descFolha; using
            # the base TItensRemun makes xsdata emit xsi:type and the XSD
            # rejects the document.
            itens.append(
                module.TItensRemunDescFolha(
                    cod_rubr=line.code,
                    ide_tab_rubr=line.ide_tab_rubr,
                    qtd_rubr=Decimal(str(line.quantity or 1)),
                    fator_rubr=(Decimal(str(line.rate)) if line.rate else None),
                    vr_rubr=Decimal(f"{line.amount:.2f}"),
                )
            )
        if not itens:
            raise ValueError("A remuneração não tem rubricas para declarar.")
        return root(
            evt_remun=root.EvtRemun(
                ide_evento=module.TIdeEventoFolha(
                    ind_retif="1",
                    ind_apuracao="1",  # 1 = mensal; 2 would be the 13th
                    per_apur=self.per_apur,
                    tp_amb=(
                        "1"
                        if (self.company_id.esocial_environment or "restrita")
                        == "producao"
                        else "2"
                    ),
                    proc_emi="1",
                    ver_proc="1.0",
                ),
                ide_empregador=module.TIdeEmpregador(
                    tp_insc=self.tp_insc, nr_insc=self.nr_insc
                ),
                ide_trabalhador=root.EvtRemun.IdeTrabalhador(
                    cpf_trab=self.cpf,
                ),
                dm_dev=[
                    root.EvtRemun.DmDev(
                        ide_dm_dev=self.per_apur,
                        cod_categ=self.cod_categ,
                        info_per_apur=root.EvtRemun.DmDev.InfoPerApur(
                            ide_estab_lot=[
                                root.EvtRemun.DmDev.InfoPerApur.IdeEstabLot(
                                    tp_insc=self.tp_insc,
                                    nr_insc=self.nr_insc,
                                    cod_lotacao=self.cod_lotacao,
                                    remun_per_apur=(
                                        root.EvtRemun.DmDev.InfoPerApur.IdeEstabLot.RemunPerApur(
                                            matricula=self.matricula or False,
                                            itens_remun=itens,
                                        )
                                    ),
                                )
                            ]
                        ),
                    )
                ],
                # ID\d{1}[A-Z0-9]{12}\d{21}: tpInsc + 12 chars of the inscription
                # + 21 digits (period + sequence), 36 chars in total
                id=(
                    f"ID{self.tp_insc}{self.nr_insc[:12]}"
                    f"{self.per_apur.replace('-', '')}"
                    f"{(self.id or 0):015d}"
                ),
            )
        )

    @api.model
    def _ensure_from_s1200(self, binding, source_xml=None, source_ref=None):
        """Audit mode: build the competences from an S-1200 binding.

        Importing the XML a bureau transmitted is what makes the received
        totalizers explainable: the S-500x compare *these* numbers with what the
        employer approved. Idempotent by (company, employee, per_apur, source_ref)
        so re-importing the same batch does not duplicate the competence.
        """
        evt = binding.evt_remun
        cpf = evt.ide_trabalhador.cpf_trab if evt.ide_trabalhador else False
        employee = (
            self.env["hr.employee"].search([("vat", "=", cpf)], limit=1)
            if cpf
            else self.env["hr.employee"]
        )
        if not employee:
            raise ValueError(f"Empregado com CPF {cpf} não encontrado")

        import calendar
        from datetime import date

        # the competence is perApur (ideDmDev is only the demonstrative id)
        per_apur = evt.ide_evento.per_apur if evt.ide_evento else False
        if not per_apur:
            raise ValueError("S-1200 sem perApur no ideEvento")
        year, month = (int(part) for part in per_apur.split("-"))
        last_day = calendar.monthrange(year, month)[1]

        created = self.browse()
        for dm_dev in evt.dm_dev or []:
            lines = []
            nr_insc = False
            cod_lotacao = False
            matricula = False
            for estab in (
                dm_dev.info_per_apur.ide_estab_lot if dm_dev.info_per_apur else []
            ):
                nr_insc = estab.nr_insc or nr_insc
                cod_lotacao = estab.cod_lotacao or cod_lotacao
                for remun in estab.remun_per_apur or []:
                    matricula = remun.matricula or matricula
                    for item in remun.itens_remun or []:
                        lines.append(
                            (
                                0,
                                0,
                                {
                                    "code": item.cod_rubr,
                                    "ide_tab_rubr": item.ide_tab_rubr,
                                    "quantity": float(item.qtd_rubr or 1),
                                    "rate": float(item.fator_rubr or 0),
                                    "amount": float(item.vr_rubr or 0),
                                    "rubrica_id": self._rubrica(item).id,
                                },
                            )
                        )
            domain = [
                ("employee_id", "=", employee.id),
                ("per_apur", "=", per_apur),
                ("company_id", "=", self.env.company.id),
            ]
            if source_ref:
                domain.append(("source_ref", "=", source_ref))
            values = {
                "employee_id": employee.id,
                "date_from": date(year, month, 1),
                "date_to": date(year, month, last_day),
                "per_apur": per_apur,
                "nr_insc": nr_insc or "",
                "cod_lotacao": cod_lotacao or "1",
                "cod_categ": dm_dev.cod_categ or "101",
                "matricula": matricula or False,
                "state": "imported",
                "source": "import",
                "source_ref": source_ref or False,
                "source_xml": source_xml,
            }
            record = self.search(domain, limit=1)
            if record:
                record.write({**values, "line_ids": [(5, 0, 0)] + lines})
            else:
                record = self.create({**values, "line_ids": lines})
            created |= record
        return created

    @api.model
    def _rubrica(self, item):
        """Map a declared rubric onto the catalogue, creating it if unknown."""
        rubrica = self.env["l10n_br_esocial.rubrica"].search(
            [("code", "=", item.cod_rubr)], limit=1
        )
        if rubrica:
            return rubrica
        return self.env["l10n_br_esocial.rubrica"].create(
            {
                "code": item.cod_rubr,
                "name": item.cod_rubr,
                "ide_tab_rubr": item.ide_tab_rubr or "1",
                "nat_rubr": "9999",
                "tp_rubr": "3",
            }
        )

    def action_build_s1200(self):
        """Declarer mode: persist the S-1200 event and its signed XML.

        The XML is rendered from the binding we just built, not by exporting the
        stored event: the generic Odoo->binding export still recurses on S-1200's
        deep nesting (dmDev > infoPerApur > ideEstabLot > remunPerApur >
        itensRemun), which is a spec_export defect tracked separately. Rendering
        from the binding is also the safer side of the trade: the document that
        is signed is exactly the one the XSD validated.
        """
        import base64

        import esociallib

        for record in self:
            if record.event_id:
                raise ValueError("Esta competência já tem um evento S-1200.")
            binding = record._s1200_binding()
            event = self.env["l10n_br_esocial.event.1200"].build_from_binding(
                "esocial", "1200", binding
            )
            xml = esociallib.render(binding)
            cert_pem, key_pem = event._esocial_certificate_pem()
            signed = esociallib.sign(xml, cert_pem, key_pem)
            errors = esociallib.validate(signed)
            if errors:
                raise ValueError("S-1200 inválido: " + "; ".join(errors))
            event.write(
                {
                    "esocial_xml": base64.b64encode(signed),
                    "esocial_xml_filename": f"1200_{event.id}.xml",
                    "esocial_state": "signed",
                    "esocial_signed_at": fields.Datetime.now(),
                }
            )
            record.write({"event_id": event.id, "state": "declared"})
        return True


class EsocialRemuneracaoLine(models.Model):
    _name = "l10n_br_esocial.remuneracao.line"
    _description = "Rubrica da remuneração (itensRemun)"
    _order = "remuneracao_id, sequence, id"

    remuneracao_id = fields.Many2one(
        "l10n_br_esocial.remuneracao", required=True, ondelete="cascade", index=True
    )
    sequence = fields.Integer(default=10)
    rubrica_id = fields.Many2one(
        "l10n_br_esocial.rubrica", string="Rubrica", ondelete="restrict"
    )
    code = fields.Char(
        string="Código", required=True, help="codRubr: código da rubrica."
    )
    ide_tab_rubr = fields.Char(
        string="Tabela",
        compute="_compute_ide_tab_rubr",
        store=True,
        readonly=False,
    )
    name = fields.Char(related="rubrica_id.name", string="Descrição")
    # hr.payslip.line vocabulary on purpose (quantity / rate / amount)
    quantity = fields.Float(string="Quantidade", digits="Product Unit of Measure")
    rate = fields.Float(string="Fator")
    amount = fields.Monetary(string="Valor", currency_field="currency_id")
    currency_id = fields.Many2one(
        related="remuneracao_id.currency_id", store=True, readonly=True
    )
    company_id = fields.Many2one(related="remuneracao_id.company_id", store=True)

    @api.depends("rubrica_id")
    def _compute_ide_tab_rubr(self):
        for line in self:
            line.ide_tab_rubr = line.rubrica_id.ide_tab_rubr or False
