# Copyright 2018 KMEE INFORMATICA LTDA
#   Gabriel Cardoso de Faria <gabriel.cardoso@kmee.com.br>
# Copyright (C) 2020 Renato Lima - Akretion <renato.lima@akretion.com.br>
# License AGPL-3 or later (http://www.gnu.org/licenses/agpl)

import base64
import io
import re
import zipfile
from datetime import datetime

import pytz
from dateutil.relativedelta import relativedelta
from erpbrasil.base import misc

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    DOCUMENT_ISSUER_COMPANY,
    DOCUMENT_STATE_CANCEL,
    EVENTO_RECEBIDO,
    MODELO_FISCAL_CFE,
    MODELO_FISCAL_CTE,
    MODELO_FISCAL_CUPOM_FISCAL_ECF,
    MODELO_FISCAL_MDFE,
    MODELO_FISCAL_NFCE,
    MODELO_FISCAL_NFE,
    MODELO_FISCAL_NFSE,
    MODELO_FISCAL_RL,
    SITUACAO_EDOC_INUTILIZADA,
)
from odoo.addons.l10n_br_fiscal_edi.constants.fiscal import (
    DOCUMENT_STATE_AUTHORIZED,
    DOCUMENT_STATE_DENIED,
)

PATH_MODELO = {
    MODELO_FISCAL_NFE: "nfe",
    MODELO_FISCAL_NFCE: "nfce",
    MODELO_FISCAL_CFE: "cfe",
    MODELO_FISCAL_CUPOM_FISCAL_ECF: "cfe_ecf",
    MODELO_FISCAL_NFSE: "nfse",
    MODELO_FISCAL_RL: "rl",
    MODELO_FISCAL_CTE: "cte",
    MODELO_FISCAL_MDFE: "mdfe",
}

SITUACAO_EDOC = [
    DOCUMENT_STATE_AUTHORIZED,
    DOCUMENT_STATE_CANCEL,
    DOCUMENT_STATE_DENIED,
    SITUACAO_EDOC_INUTILIZADA,
]


class FiscalClosing(models.Model):
    _name = "l10n_br_fiscal.closing"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _description = "Fiscal Closing Period"

    @api.depends("month", "year", "export_type")
    def _compute_name(self):
        for record in self:
            if record.export_type == "period":
                record.name = f"{record.month}/{record.year}"
                record.file_name = f"{record.month}-{record.year}.zip"
            else:
                today = fields.Date.context_today(record)
                record.name = today.strftime("%d/%m/%Y")
                record.file_name = today.strftime("%Y-%m-%d") + ".zip"

    state = fields.Selection(
        selection=[("draft", "Draft"), ("open", "Open"), ("closed", "Closed")],
        default="draft",
        readonly=True,
    )

    name = fields.Char(compute="_compute_name", store=True, index=True)

    file_name = fields.Char(compute="_compute_name", store=True, index=True)

    year = fields.Char(index=True)

    month = fields.Char(size=2, index=True)

    zip_file = fields.Binary(readonly=True)

    export_type = fields.Selection(
        selection=[("period", "By Period"), ("all", "All")],
        string="Export",
        default="period",
        required=True,
    )

    group_folder = fields.Boolean(string="Group documents")

    include_pdf_file = fields.Boolean(string="Include PDF files")

    raiz = fields.Char(string="Folder structure path", default=False)

    document_nfe_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document",
        string=" NFe Documents",
        inverse_name="close_id",
        domain=[("document_type", "=", MODELO_FISCAL_NFE)],
    )

    document_nfce_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document",
        string="NFCe Documents",
        inverse_name="close_id",
        domain=[("document_type", "=", MODELO_FISCAL_NFCE)],
    )

    document_cfe_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document",
        string="CFe Documents",
        inverse_name="close_id",
        domain=[("document_type", "=", MODELO_FISCAL_CFE)],
    )

    document_cfeecf_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document",
        string="CFe ECF Documents",
        inverse_name="close_id",
        domain=[("document_type", "=", MODELO_FISCAL_CUPOM_FISCAL_ECF)],
    )

    document_nfse_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document",
        string="NFSe Documents",
        inverse_name="close_id",
        domain=[("document_type", "=", MODELO_FISCAL_NFSE)],
    )

    document_rl_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document",
        string="RL Documents",
        inverse_name="close_id",
        domain=[("document_type", "=", MODELO_FISCAL_RL)],
    )

    document_cte_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document",
        string="CTE Documents",
        inverse_name="close_id",
        domain=[("document_type", "=", MODELO_FISCAL_CTE)],
    )

    document_mdfe_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document",
        string="MDFe Documents",
        inverse_name="close_id",
        domain=[("document_type", "=", MODELO_FISCAL_MDFE)],
    )

    attachment_ids = fields.Many2many(
        comodel_name="ir.attachment", string="Other accountant files"
    )

    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Company",
        default=lambda self: self.env.company,
    )

    file_icms = fields.Binary(string="ICMS")

    file_icms_st = fields.Binary(string="ICMS ST")

    file_ipi = fields.Binary(string="IPI")

    file_iss = fields.Binary(string="ISS")

    file_pis = fields.Binary(string="PIS")

    file_cofins = fields.Binary(string="COFINS")

    file_csll = fields.Binary(string="CSLL")

    file_irpj = fields.Binary(string="IRPJ")

    file_simples = fields.Binary(string="National Simple Taxes")

    file_honorarios = fields.Binary(string="Accountant Fee")

    block = fields.Boolean(string="Block period", help="Avoid new fiscal moves")

    notes = fields.Text(string="Accountant notes")

    _sql_constraints = [
        (
            "fiscal_closing_unique",
            "unique (company_id, month, year, export_type)",
            "The closing must be unique for the company in a period of time.",
        )
    ]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if vals.get("month"):
                vals["month"] = vals["month"].zfill(2)
        return super().create(vals_list)

    def write(self, vals):
        if vals.get("month"):
            vals["month"] = vals["month"].zfill(2)
        return super().write(vals)

    @api.constrains("export_type", "month", "year")
    def _check_period(self):
        for record in self.filtered(lambda c: c.export_type == "period"):
            month, year = record.month or "", record.year or ""
            if not (
                month.isdigit()
                and 1 <= int(month) <= 12
                and year.isdigit()
                and len(year) == 4
            ):
                raise ValidationError(_("Inform a valid month (1-12) and year."))

    def _tz(self):
        return pytz.timezone(self.company_id.partner_id.tz or self.env.user.tz or "UTC")

    def _local_date(self, value):
        return pytz.utc.localize(value).astimezone(self._tz())

    @staticmethod
    def _safe_name(value):
        value = re.sub(r"[\\/]", "-", str(value or ""))
        return "_" if value in ("", ".", "..") else value

    def _period_date(self, document):
        return (
            document.date_in_out
            or document.invalidate_date
            or document.document_date
            or document.create_date
        )

    def _document_path(self, document):
        fsc_op_type = {"out": "Outbound", "in": "Inbound", "all": "All"}
        serie = (document.document_serie or "").zfill(3)
        if self.group_folder:
            number = misc.punctuation_rm(str(document.document_number)).zfill(9)
            serie = f"{serie}-{number}"
        path = [
            misc.punctuation_rm(document.company_id.vat),
            self._local_date(self._period_date(document)).strftime("%m-%Y"),
            document.issuer,
        ]
        if document.issuer != DOCUMENT_ISSUER_COMPANY:
            path.append(misc.punctuation_rm(document.partner_cnpj_cpf or ""))
        path += [
            PATH_MODELO[document.document_type_id.code],
            fsc_op_type.get(document.fiscal_operation_type),
            serie,
        ]
        return "/".join(self._safe_name(segment) for segment in path)

    def _date_range(self):
        tz = self._tz()
        date_min = tz.localize(datetime(int(self.year), int(self.month), 1))
        date_max = tz.localize(date_min.replace(tzinfo=None) + relativedelta(months=1))
        return (
            date_min.astimezone(pytz.utc).replace(tzinfo=None),
            date_max.astimezone(pytz.utc).replace(tzinfo=None),
        )

    def _base_domain(self):
        domain = [("document_type", "in", list(PATH_MODELO))]
        if self.company_id:
            domain.append(("company_id", "in", self.company_id.ids))
        return domain

    def _document_domain(self):
        domain = self._base_domain() + [("state_edoc", "in", SITUACAO_EDOC)]
        if self.export_type == "period":
            date_min, date_max = self._date_range()
            # not closed and (date_in_out in the period
            # or no date_in_out and invalidate_date in the period)
            domain += [
                ("close_id", "=", False),
                "|",
                "&",
                ("date_in_out", ">=", date_min),
                ("date_in_out", "<", date_max),
                "&",
                ("date_in_out", "=", False),
                "&",
                ("invalidate_date", ">=", date_min),
                ("invalidate_date", "<", date_max),
            ]
        return domain

    def _late_event_domain(self):
        """Documents closed in a previous period with an event in this one"""
        date_min, date_max = self._date_range()
        # closed by another closing and (cancellation or correction in the period)
        return self._base_domain() + [
            ("close_id", "not in", [False, self.id]),
            "|",
            "&",
            ("cancel_event_id.protocol_date", ">=", date_min),
            ("cancel_event_id.protocol_date", "<", date_max),
            "&",
            ("correction_event_ids.protocol_date", ">=", date_min),
            ("correction_event_ids.protocol_date", "<", date_max),
        ]

    def _prefetch_third_party_attachments(self, documents):
        """Batch-fetch ir.attachment records for third-party documents.

        Returns a dict mapping document.id -> ir.attachment recordset.
        """
        third_party_docs = documents.filtered(
            lambda d: d.issuer != DOCUMENT_ISSUER_COMPANY
        )
        attaches_by_doc = {
            doc.id: self.env["ir.attachment"] for doc in third_party_docs
        }
        if not third_party_docs:
            return attaches_by_doc

        for att in self.env["ir.attachment"].search(
            [
                ("res_model", "=", "l10n_br_fiscal.document"),
                ("res_id", "in", third_party_docs.ids),
            ]
        ):
            attaches_by_doc[att.res_id] |= att

        if "move_ids" in third_party_docs._fields:
            docs_by_move = {}
            for doc in third_party_docs:
                for move_id in doc.move_ids.ids:
                    docs_by_move.setdefault(move_id, []).append(doc.id)
            for att in self.env["ir.attachment"].search(
                [
                    ("res_model", "=", "account.move"),
                    ("res_id", "in", list(docs_by_move)),
                ]
            ):
                for doc_id in docs_by_move[att.res_id]:
                    attaches_by_doc[doc_id] |= att

        return attaches_by_doc

    @staticmethod
    def _registered_corrections(document):
        # a refused letter reuses the number of the registered one
        return document.correction_event_ids.filtered(
            lambda event: event.status_code in EVENTO_RECEBIDO
        )

    def _add_to_zip(self, zip_archive, path, attachments):
        for attachment in attachments:
            arcname = f"{path}/{self._safe_name(attachment.name)}"
            if arcname not in zip_archive.NameToInfo:
                zip_archive.writestr(arcname, attachment.raw or b"")
        return bool(attachments)

    def _fill_zip(self, zip_archive):
        documents = self.env["l10n_br_fiscal.document"].search(self._document_domain())
        exported = self.env["l10n_br_fiscal.document"]

        for document in documents.filtered("invalidate_event_id"):
            path = "/".join(
                [misc.punctuation_rm(document.company_id.vat), "invalidate_numbers"]
            )
            if self._add_to_zip(
                zip_archive, path, document.invalidate_event_id.file_response_id
            ):
                exported |= document

        attaches_by_doc = self._prefetch_third_party_attachments(documents)

        for document in documents:
            if document.issuer == DOCUMENT_ISSUER_COMPANY:
                attachments = (
                    document.authorization_event_id.file_response_id
                    | document.cancel_event_id.file_response_id
                    | self._registered_corrections(document).file_response_id
                )
                if self.include_pdf_file:
                    attachments |= document.file_report_id
            else:
                attachments = attaches_by_doc[document.id]
            if self._add_to_zip(
                zip_archive, self._document_path(document), attachments
            ):
                exported |= document

        if self.export_type == "period":
            date_min, date_max = self._date_range()
            late_documents = self.env["l10n_br_fiscal.document"].search(
                self._late_event_domain()
            )
            for document in late_documents:
                events = (
                    document.cancel_event_id | self._registered_corrections(document)
                ).filtered(
                    lambda e: e.protocol_date and date_min <= e.protocol_date < date_max
                )
                self._add_to_zip(
                    zip_archive,
                    self._document_path(document),
                    events.file_response_id,
                )
            exported.write({"close_id": self.id})

    def action_export(self):
        archive = io.BytesIO()
        with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zip_archive:
            self._fill_zip(zip_archive)
        self.write({"zip_file": base64.b64encode(archive.getvalue()), "state": "open"})

    def action_close(self):
        """Sobrescrever este método para, notificar seguidores,
        processar documentos anexos, criar contas a pagar"""
        self.state = "closed"
