# Copyright (C) 2013  Renato Lima - Akretion
# Copyright (C) 2019  KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from ast import literal_eval

from erpbrasil.base.fiscal.edoc import ChaveEdoc

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..constants.fiscal import (
    COMMENT_TYPE_COMMERCIAL,
    COMMENT_TYPE_FISCAL,
    DOCUMENT_EDOC_LOCKED_FIELDS,
    DOCUMENT_ISSUER_COMPANY,
    DOCUMENT_ISSUER_DICT,
    DOCUMENT_ISSUER_PARTNER,
    DOCUMENT_STATE_CANCEL,
    DOCUMENT_STATE_DRAFT,
    DOCUMENT_STATE_OPEN,
    DOCUMENT_STATES,
    EDOC_PURPOSE,
    EDOC_PURPOSE_CREDITO,
    EDOC_PURPOSE_DEBITO,
    EDOC_PURPOSE_NORMAL,
    EDOC_REFUND_CREDIT_TYPE,
    EDOC_REFUND_DEBIT_TYPE,
    FISCAL_IN_OUT_DICT,
    MODELO_FISCAL_CTE,
    MODELO_FISCAL_NFCE,
    MODELO_FISCAL_NFE,
    MODELO_FISCAL_NFSE,
    PUBLIC_ENTIRY_TYPE,
    SITUACAO_EDOC_AUTORIZADA,
    SITUACAO_EDOC_DENEGADA,
    SITUACAO_EDOC_DICT,
    SITUACAO_EDOC_INUTILIZADA,
    SITUACAO_FISCAL,
)


class Document(models.Model):
    """
    Base implementation for Brazilian fiscal documents.

    This model serves as the foundational structure for various fiscal
    documents within the Brazilian localization. It's designed to be
    extensible, allowing other OCA modules to build upon it, ideally
    minimizing the need for additional custom coding for common fiscal
    document functionalities.

    Key aspects to note:
    - The fiscal document manages two primary states:
        - Electronic Document State (`state_edoc`): Reflects the status
          of the document in its electronic lifecycle (e.g., Draft,
          Authorized, Cancelled).
        - Fiscal State (`state_fiscal`): Represents the document's status
          from a purely fiscal accounting perspective (e.g., Regular,
          Cancelled for fiscal purposes). This state is less automated
          and often managed by the fiscal responsible to ensure correct
          reporting, such as in SPED Fiscal.

    This model inherits common fields and methods from
    `l10n_br_fiscal.document.mixin` and includes features for document
    numbering, key validation, partner and company fiscal details, line
    items and returns.
    """

    _name = "l10n_br_fiscal.document"
    _inherit = [
        "l10n_br_fiscal.document.mixin",
        "mail.thread",
        "mail.activity.mixin",
    ]
    _description = "Fiscal Document"
    _check_company_auto = True

    name = fields.Char(
        compute="_compute_name",
        store=True,
        index=True,
    )

    state_edoc = fields.Selection(
        selection=DOCUMENT_STATES,
        string="Situação e-doc",
        default=DOCUMENT_STATE_DRAFT,
        copy=False,
        required=True,
        readonly=True,
        # tracking=True,
        index=True,
    )

    edoc_is_locked = fields.Boolean(
        compute="_compute_edoc_is_locked",
        help="Technical field: True when fiscal header and line data must "
        "stay immutable in the views and through ORM writes.",
    )

    @api.depends("state_edoc", "issuer")
    def _compute_edoc_is_locked(self):
        for doc in self:
            if doc.issuer == DOCUMENT_ISSUER_COMPANY:
                # A document waiting to be sent can still be corrected. Once
                # transmitted, rejected, authorized or cancelled, its fiscal
                # data is immutable unless the workflow returns it to draft.
                doc.edoc_is_locked = doc.state_edoc not in (
                    DOCUMENT_STATE_DRAFT,
                    DOCUMENT_STATE_OPEN,
                )
            else:
                # Partner-issued documents are local records of a third-party
                # document and remain editable except once cancelled.
                doc.edoc_is_locked = doc.state_edoc == DOCUMENT_STATE_CANCEL

    state_fiscal = fields.Selection(
        selection=SITUACAO_FISCAL,
        string="Situação Fiscal",
        copy=False,
        # tracking=True,
        index=True,
    )

    fiscal_operation_id = fields.Many2one(
        "l10n_br_fiscal.operation",
        string="Fiscal Operation",
        domain="[('state', '=', 'approved')]",
    )

    fiscal_operation_type = fields.Selection(
        store=True,
    )

    rps_number = fields.Char(
        string="RPS Number",
        copy=False,
        index=True,
        unaccent=False,
    )

    document_date = fields.Datetime(
        copy=False,
    )

    user_id = fields.Many2one(
        comodel_name="res.users",
        string="User",
        index=True,
        default=lambda self: self.env.user,
    )

    document_electronic = fields.Boolean(
        related="document_type_id.electronic",
        string="Electronic?",
        store=True,
    )

    date_in_out = fields.Datetime(
        string="Date IN/OUT",
        copy=False,
    )

    document_related_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document.related",
        inverse_name="document_id",
        string="Fiscal Document Related",
    )

    partner_id = fields.Many2one(
        comodel_name="res.partner",
        string="Partner",
        inverse="_inverse_partner_id",
    )

    @api.onchange("partner_id")
    def _inverse_partner_id(self):
        for doc in self:
            for line in doc.fiscal_line_ids:
                if line.partner_id != doc.partner_id:
                    line.partner_id = doc.partner_id

    partner_shipping_id = fields.Many2one(
        comodel_name="res.partner",
        string="Shipping Address",
    )

    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Company",
        default=lambda self: self.env.company,
    )

    fiscal_line_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document.line",
        inverse_name="document_id",
        string="Document Lines",
        copy=True,
        check_company=True,
    )

    edoc_purpose = fields.Selection(
        selection=EDOC_PURPOSE,
        string="Finalidade",
        default=EDOC_PURPOSE_NORMAL,
        compute="_compute_edoc_purpose",
        store=True,
        precompute=True,
    )

    edoc_refund_debit_type = fields.Selection(
        selection=EDOC_REFUND_DEBIT_TYPE,
        string="Tipo de Nota de Débito",
        compute="_compute_edoc_refund_type",
        store=True,
        readonly=False,
        precompute=True,
    )

    edoc_refund_credit_type = fields.Selection(
        selection=EDOC_REFUND_CREDIT_TYPE,
        string="Tipo de Nota de Crédito",
        compute="_compute_edoc_refund_type",
        store=True,
        readonly=False,
        precompute=True,
    )

    public_entity_type = fields.Selection(
        selection=PUBLIC_ENTIRY_TYPE,
        string="Tipo de Entidade Governamental",
    )

    document_type = fields.Char(
        string="Document Type Code",
        related="document_type_id.code",
        store=True,
    )

    imported_document = fields.Boolean(string="Imported", copy=False)

    xml_error_message = fields.Text(
        readonly=True,
        string="XML validation errors",
        copy=False,
    )

    currency_id = fields.Many2one(
        related="company_id.currency_id",
        comodel_name="res.currency",
        string="Currency",
    )

    # this related "state" field is required for the status bar widget
    # while state_edoc avoids colliding with the state field
    # of objects where the fiscal mixin might be injected.
    state = fields.Selection(related="state_edoc", string="State")

    transport_modal = fields.Selection(
        selection=[
            ("01", "Rodoviário"),
            ("02", "Aéreo"),
            ("03", "Aquaviário"),
            ("04", "Ferroviário"),
            ("05", "Dutoviário"),
            ("06", "Multimodal"),
        ],
        string="Modal de Transporte",
    )

    service_provider = fields.Selection(
        selection=[
            ("0", "Remetente"),
            ("1", "Expedidor"),
            ("2", "Recebedor"),
            ("3", "Destinatário"),
            ("4", "Outros"),
        ],
        string="Tomador do Serviço",
    )
    partner_legal_name = fields.Char(
        string="Legal Name",
        related="partner_id.legal_name",
    )
    partner_cnpj_cpf = fields.Char(
        string="CNPJ",
        related="partner_id.vat",
    )
    partner_l10n_br_ie_code = fields.Char(
        string="State Tax Number",
        related="partner_id.l10n_br_ie_code",
    )

    processador_edoc = fields.Selection(
        related="company_id.processador_edoc",
    )
    company_l10n_br_ie_code_st = fields.Char(
        string="Company ST State Tax Number",
    )

    fiscal_additional_data = fields.Text()

    customer_additional_data = fields.Text()

    @api.constrains("document_key")
    def _check_key(self):
        for record in self:
            if not record.document_key:
                return

            documents = record.env["l10n_br_fiscal.document"].search_count(
                [
                    ("id", "!=", record.id),
                    ("company_id", "=", record.company_id.id),
                    ("issuer", "=", record.issuer),
                    ("document_key", "=", record.document_key),
                    (
                        "document_type",
                        "in",
                        (
                            MODELO_FISCAL_CTE,
                            MODELO_FISCAL_NFCE,
                            MODELO_FISCAL_NFE,
                            MODELO_FISCAL_NFSE,
                        ),
                    ),
                    ("state", "!=", "cancelada"),
                ]
            )

            if documents:
                raise ValidationError(
                    _("There is already a fiscal document with this key: {} !").format(
                        record.document_key
                    )
                )
            else:
                record._check_key_layout()

    def _check_key_layout(self):
        """Validate the layout of the key; the duplicate search runs before it."""
        self.ensure_one()
        ChaveEdoc(chave=self.document_key, validar=True)

    @api.constrains("document_number")
    def _check_number(self):
        for record in self:
            if not record.document_number:
                return
            domain = [
                ("id", "!=", record.id),
                ("company_id", "=", record.company_id.id),
                ("issuer", "=", record.issuer),
                ("document_type_id", "=", record.document_type_id.id),
                ("document_serie", "=", record.document_serie),
                ("document_number", "=", record.document_number),
            ]

            invalid_number = False

            if record.issuer == DOCUMENT_ISSUER_PARTNER:
                domain.append(("partner_id", "=", record.partner_id.id))
            else:
                if record.document_serie_id:
                    invalid_number = record.document_serie_id._is_invalid_number(
                        record.document_number
                    )

            documents = record.env["l10n_br_fiscal.document"].search_count(domain)

            if documents or invalid_number:
                raise ValidationError(
                    _(
                        "There is already a fiscal document with this "
                        "Serie: %(serie)s, Number: %(number)s!",
                        serie=record.document_serie,
                        number=record.document_number,
                    )
                )

    @api.onchange("document_date")
    def _onchange_document_date(self):
        """Map the lines again on the rules in force on the new date.

        The mapping reads the document date to choose the rules by validity, so a
        date typed after the lines were added would keep the taxes of the previous
        date. It is an onchange and not a dependency of the compute methods because
        the date is also written by code (the invoice date drives it in
        l10n_br_account) and the lines must not be mapped again by those writes.
        """
        for line in self._get_amount_lines():
            line._compute_fiscal_operation_line_id()
            line._compute_fiscal_tax_ids()

    @api.onchange("fiscal_operation_type")
    def _onchange_fiscal_operation_type(self):
        domain = [("state", "=", "approved")]
        if self.fiscal_operation_type:
            domain.append(("fiscal_operation_type", "=", self.fiscal_operation_type))
        if (
            self.fiscal_operation_id
            and self.fiscal_operation_id.fiscal_operation_type
            != self.fiscal_operation_type
        ):
            self.fiscal_operation_id = False
        return {"domain": {"fiscal_operation_id": domain}}

    def _compute_document_name(self):
        self.ensure_one()
        name = ""
        type_serie_number = ""

        if self.document_type:
            type_serie_number += self.document_type
        if self.document_serie:
            type_serie_number += "/" + self.document_serie.zfill(3)
        if self.document_number or self.rps_number:
            type_serie_number += "/" + (self.document_number or self.rps_number)

        if self._context.get("fiscal_document_complete_name"):
            name += DOCUMENT_ISSUER_DICT.get(self.issuer, "")
            if self.issuer == DOCUMENT_ISSUER_COMPANY and self.fiscal_operation_type:
                name += "/" + FISCAL_IN_OUT_DICT.get(self.fiscal_operation_type, "")
            name += "/" + type_serie_number
            if self.document_date:
                name += " - " + self.document_date.strftime("%d/%m/%Y")
            if not self.partner_id.vat:
                name += " - " + _("Unidentified Consumer")
            elif self.partner_id.legal_name:
                name += " - " + self.partner_id.legal_name
                name += " - " + self.partner_id.vat
            else:
                name += " - " + self.partner_id.name
                name += " - " + self.partner_id.vat
        elif self._context.get("fiscal_document_no_company"):
            name += type_serie_number
        else:
            name += "{name}/{type_serie_number}".format(
                name=self.company_id.name or "",
                type_serie_number=type_serie_number,
            )
        return name

    def name_get(self):
        res = []
        for record in self:
            res.append((record.id, record._compute_document_name()))
        return res

    @api.depends(
        "issuer",
        "fiscal_operation_type",
        "document_type",
        "document_serie",
        "document_number",
        "document_date",
        "partner_id",
    )
    def _compute_name(self):
        for r in self:
            r.name = r._compute_document_name()

    @api.model
    def _get_fiscal_lines_field_name(self):
        return "fiscal_line_ids"

    @api.model
    def _get_document_type_form_views(self):
        """Map document type codes to the xmlid of their own form view.

        The module of an electronic document (l10n_br_nfe, l10n_br_cte...)
        defines its form as a primary view of ``l10n_br_fiscal_edi.document_form``
        rather than as an extension of the generic form, so the generic form
        and the forms of the other document types are left untouched. It
        registers that view here, so a document opened from a generic place
        (a many2one link, a list of several document types, the invoice...)
        is shown with the form of its own type.
        """
        return {}

    @api.model
    def _get_document_type_form_view_id(self, document_type):
        """Return the id of the form view of a document type code, or False
        when the type has no form of its own (the generic form is used)."""
        xmlid = self._get_document_type_form_views().get(document_type)
        view = xmlid and self.env.ref(xmlid, raise_if_not_found=False)
        return view.id if view else False

    def get_formview_id(self, access_uid=None):
        if len(self) == 1:
            view_id = self._get_document_type_form_view_id(self.document_type)
            if view_id:
                return view_id
        return super().get_formview_id(access_uid=access_uid)

    def _import_document_serie(self):
        """Serie of an imported document issued by the company, by its code."""
        self.ensure_one()
        if self.document_serie_id:
            return self.document_serie_id
        serie = self.env["l10n_br_fiscal.document.serie"].search(
            [
                ("company_id", "=", self.company_id.id),
                ("document_type_id", "=", self.document_type_id.id),
                ("code", "=", self.document_serie),
            ],
            limit=1,
        )
        if not serie:
            raise UserError(
                _(
                    "Configure the serie %(serie)s of %(document_type)s for "
                    "%(company)s before importing the documents it issued.",
                    serie=self.document_serie,
                    document_type=self.document_type_id.name,
                    company=self.company_id.name,
                )
            )
        return serie

    def _get_edoc_changed_fields(self, locked_fields, vals):
        """Return protected fields whose normalized value really changes."""
        changed = set()
        for name in locked_fields:
            field = self._fields[name]
            if field.type in ("one2many", "many2many"):
                changed.add(name)
                continue
            current = field.convert_to_cache(self[name], self, validate=False)
            new = field.convert_to_cache(vals[name], self, validate=False)
            if current != new:
                changed.add(name)
        return changed

    def _check_edoc_locked(self, locked_fields=(), vals=None):
        """Reject fiscal changes after transmission or cancellation.

        ``locked_fields`` is empty when a caller protects a whole fiscal line
        (create, write or unlink). The context bypass is reserved for workflow
        callbacks that must persist protocol data on a transmitted document.
        """
        if self.env.context.get("skip_edoc_lock"):
            return
        for record in self.filtered("edoc_is_locked"):
            if record.id != record._origin.id:
                # Initialization writes on a new historical/imported document
                # are not edits of an already transmitted record.
                continue
            changed_fields = set(locked_fields)
            if locked_fields:
                changed_fields = record._get_edoc_changed_fields(
                    locked_fields, vals or {}
                )
                if not changed_fields:
                    continue
            labels = ""
            if changed_fields:
                labels = ", ".join(
                    sorted(
                        field["string"]
                        for field in record.fields_get(list(changed_fields)).values()
                    )
                )
            raise UserError(
                _(
                    "Fiscal document %(number)s is locked in status %(state)s. "
                    "Its fiscal header and lines cannot be changed. Reset it "
                    "to draft or use the proper SEFAZ event.%(fields)s",
                    number=record.document_number or record.display_name,
                    state=SITUACAO_EDOC_DICT.get(record.state_edoc, record.state_edoc),
                    fields=_("\nFields: %s", labels) if labels else "",
                )
            )

    def write(self, vals):
        locked_fields = DOCUMENT_EDOC_LOCKED_FIELDS.intersection(vals)
        if locked_fields:
            self._check_edoc_locked(locked_fields, vals=vals)
        return super().write(vals)

    def unlink(self):
        forbidden_states_unlink = [
            DOCUMENT_STATE_OPEN,
            SITUACAO_EDOC_AUTORIZADA,
            DOCUMENT_STATE_CANCEL,
            SITUACAO_EDOC_DENEGADA,
            SITUACAO_EDOC_INUTILIZADA,
        ]

        for record in self.filtered(lambda d: d.state_edoc in forbidden_states_unlink):
            raise ValidationError(
                _(
                    "You cannot delete fiscal document number %(number)s with "
                    "the status: %(state)s!",
                    number=record.document_number,
                    state=record.state_edoc,
                )
            )

        return super().unlink()

    def _create_return(self):
        return_docs = self.env[self._name]
        for record in self:
            fsc_op = record.fiscal_operation_id.return_fiscal_operation_id
            if not fsc_op:
                raise ValidationError(
                    _(
                        "The fiscal operation {} has no return Fiscal Operation defined"
                    ).format(record.fiscal_operation_id)
                )

            new_doc = record.copy()
            new_doc.fiscal_operation_id = fsc_op

            for line in new_doc.fiscal_line_ids:
                fsc_op_line = line.fiscal_operation_id.return_fiscal_operation_id
                if not fsc_op_line:
                    raise ValidationError(
                        _(
                            "The fiscal operation {} has no return Fiscal "
                            "Operation defined"
                        ).format(line.fiscal_operation_id)
                    )
                line.fiscal_operation_id = fsc_op_line
            return_docs |= new_doc
        return return_docs

    def action_create_return(self):
        action = self.env.ref("l10n_br_fiscal.document_all_action").read()[0]
        return_docs = self._create_return()

        if return_docs:
            action["domain"] = literal_eval(action["domain"] or "[]")
            action["domain"].append(("id", "in", return_docs.ids))

        return action

    def _document_export(self, **kwargs):
        """Placeholder for modules to implement their own export logic."""
        pass

    # the following actions are meant to be implemented in other modules such as
    # l10n_br_fiscal_edi. They are defined here so they can be overriden in modules
    # that don't depend on l10n_br_fiscal_edi (such as l10n_br_account).

    def action_document_confirm(self):
        """Open the fiscal document, changing its state to 'open'"""
        self.write({"state_edoc": DOCUMENT_STATE_OPEN})

    def action_document_back2draft(self):
        """Reset the fiscal document to draft, changing its state to 'draft'"""
        self.write({"state_edoc": DOCUMENT_STATE_DRAFT})

    def action_document_cancel(self):
        """Cancel the fiscal document, changing its state to 'cancel'"""
        self.write({"state_edoc": DOCUMENT_STATE_CANCEL})

    def action_document_send(self):
        """Placeholder to be overridden by l10n_br_fiscal_edi. Defined here
        so that l10n_br_account (which does not depend on l10n_br_fiscal_edi)
        can call it without crashing.
        """
        pass

    def action_document_invalidate(self):
        """Placeholder to be overridden by l10n_br_fiscal_edi. Defined here
        so that l10n_br_account (which does not depend on l10n_br_fiscal_edi)
        can call it without crashing.
        """
        pass

    def view_xml(self):
        """Placeholder to be overridden by l10n_br_fiscal_edi. Defined here
        so that l10n_br_account (which does not depend on l10n_br_fiscal_edi)
        can call it without crashing.
        """
        pass

    def view_pdf(self):
        """Placeholder to be overridden by l10n_br_fiscal_edi. Defined here
        so that l10n_br_account (which does not depend on l10n_br_fiscal_edi)
        can call it without crashing.
        """
        pass

    def _edoc_needs_sefaz_action(self):
        """True when cancelling/resetting the e-doc requires a SEFAZ
        round-trip, so the driving account.move flow must NOT touch it.

        Base fiscal documents have no SEFAZ lifecycle, so they never do.
        Overridden in l10n_br_fiscal_edi for authorized/in-transit docs.
        """
        self.ensure_one()
        return False

    def action_document_cancel_from_move(self):
        """Best-effort cancel triggered by cancelling the linked move.

        Cancels only e-docs that do not need a SEFAZ event; SEFAZ-locked
        ones are left untouched so the accounting user can still cancel or
        adjust the move without being blocked.
        """
        for doc in self:
            if doc.state_edoc == DOCUMENT_STATE_CANCEL:
                continue
            if doc._edoc_needs_sefaz_action():
                continue
            doc.action_document_cancel()

    def action_document_back2draft_from_move(self):
        """Best-effort reset-to-draft triggered by resetting the move.

        Resets only e-docs that do not need a SEFAZ event; SEFAZ-locked
        ones are left untouched so the move can still be reset to draft.
        """
        for doc in self:
            if doc.state_edoc == DOCUMENT_STATE_DRAFT:
                continue
            if doc._edoc_needs_sefaz_action():
                continue
            doc.action_document_back2draft()

    @api.depends("fiscal_operation_id")
    def _compute_edoc_purpose(self):
        for record in self:
            record.edoc_purpose = record.fiscal_operation_id.edoc_purpose

    @api.depends("edoc_purpose")
    def _compute_edoc_refund_type(self):
        # Only a credit (debit) note has a credit (debit) note type
        for record in self:
            if record.edoc_purpose != EDOC_PURPOSE_CREDITO:
                record.edoc_refund_credit_type = False
            if record.edoc_purpose != EDOC_PURPOSE_DEBITO:
                record.edoc_refund_debit_type = False

    def __document_comment_vals(self):
        return {
            "user": self.env.user,
            "ctx": self._context,
            "doc": self,
        }

    def _document_comment(self):
        for d in self:
            # Fiscal Comments
            d.fiscal_additional_data = d.comment_ids.filtered(
                lambda c: c.comment_type == COMMENT_TYPE_FISCAL
            ).compute_message(
                d.__document_comment_vals(), d.manual_fiscal_additional_data
            )

            # Commercial Comments
            d.customer_additional_data = d.comment_ids.filtered(
                lambda c: c.comment_type == COMMENT_TYPE_COMMERCIAL
            ).compute_message(
                d.__document_comment_vals(), d.manual_customer_additional_data
            )
            d.fiscal_line_ids._document_comment()
