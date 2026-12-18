# Copyright 2026 Engenere (<https://engenere.one>).
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
import base64
import re
import zipfile
from io import BytesIO

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class L10nBrFiscalDfeDocument(models.Model):
    """Generic DF-e document, grouped by access key.

    Fiscal document agnostic. Fiscal type specific behaviors (import,
    PDF generation, manifestation...) are implemented by inheritance in
    modules such as l10n_br_nfe_dfe or l10n_br_cte_dfe.
    """

    _name = "l10n_br_fiscal_dfe.document"
    _inherit = ["mail.thread"]
    _mail_post_access = "read"
    _description = "Fiscal document from distribution service"
    _order = "id desc"

    _sql_constraints = [
        (
            "access_key_company_uniq",
            "unique(access_key, company_id)",
            "A DFe with this access key already exists for this company.",
        ),
    ]

    access_key = fields.Char(size=50, required=True, index=True)

    fiscal_type = fields.Selection(
        selection=[("nfe", "NF-e"), ("cte", "CT-e")],
        index=True,
    )

    dfe_ids = fields.One2many(
        comodel_name="l10n_br_fiscal_dfe.dfe",
        inverse_name="dfe_document_id",
        string="DF-e records",
    )

    emitter = fields.Char(size=60)

    vat = fields.Char(string="CNPJ/CPF", size=18)

    currency_id = fields.Many2one(
        comodel_name="res.currency",
        default=lambda self: self.env.company.currency_id,
    )

    document_amount = fields.Monetary(string="Document Total Value")

    document_state = fields.Char(
        string="State Code",
        help="Document situation code as received from the distribution "
        "service (semantics depend on the fiscal document type).",
    )

    document_state_label = fields.Char(
        string="State",
        compute="_compute_document_state_label",
    )

    document_number = fields.Char(size=18)

    document_emission_date = fields.Datetime(string="Emission Date")

    # A national NFS-e DPS series has up to 5 characters (TSSerieDPS).
    serie = fields.Char(size=5)

    color_status = fields.Selection(
        [
            ("green", "Complete"),
            ("blue", "Summary"),
            ("muted", "Cancelled/Denied"),
        ],
        compute="_compute_color_status",
        store=True,
    )

    company_id = fields.Many2one(
        comodel_name="res.company",
        required=True,
        default=lambda self: self.env.company.id,
        index=True,
    )

    partner_id = fields.Many2one(
        comodel_name="res.partner",
        string="Partner",
        compute="_compute_partner_id",
        store=True,
    )

    is_own_document = fields.Boolean(
        string="Own Document",
        compute="_compute_is_own_document",
        store=True,
        help="True when the emitter CNPJ in the access key matches the company CNPJ.",
    )

    fiscal_document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document",
        string="Fiscal Document",
        compute="_compute_fiscal_document_id",
        search="_search_fiscal_document_id",
        help="Fiscal document already imported with this access key.",
    )

    utilization = fields.Selection(
        selection=[
            ("available", "Available"),
            ("posted", "Posted"),
        ],
        compute="_compute_utilization",
        search="_search_utilization",
        help="Available while the document is still authorized at the "
        "source and no vendor bill is posted. Posted while a vendor "
        "bill is posted. Empty when the source cancelled or denied "
        "the document.",
    )

    import_block_reason = fields.Char(
        string="Block Reason",
        compute="_compute_import_block_reason",
        help="Why this document cannot be imported. Empty when the import "
        "can proceed.",
    )

    def _creation_subtype(self):
        # Lifecycle notes are logged explicitly; do not add a generic note.
        return self.env["mail.message.subtype"]

    def _creation_message(self):
        return False

    @api.model_create_multi
    def create(self, vals_list):
        records = super(
            L10nBrFiscalDfeDocument, self.with_context(mail_create_nolog=True)
        ).create(vals_list)
        for record in records:
            record._log_dfe_history("capture", dfe=record.dfe_ids[:1])
            imported_document = record.fiscal_document_id.filtered("imported_document")
            if imported_document:
                record._log_dfe_history("import", imported_document=imported_document)
        return records

    def write(self, vals):
        old_states = (
            {record.id: record.document_state for record in self}
            if "document_state" in vals
            else {}
        )
        result = super().write(vals)
        if "document_state" in vals:
            for record in self:
                if record.document_state == old_states[record.id]:
                    continue
                event = False
                if record.document_state == "3":
                    event = record.dfe_ids.filtered(
                        lambda dfe, inbox=record: dfe.document_type_dfe == "event"
                        and inbox._dfe_is_cancel_event(dfe)
                    )[:1]
                record._log_dfe_history(
                    "cancel" if record.document_state == "3" else "state",
                    dfe=event,
                    old_state=old_states[record.id],
                )
        return result

    @api.depends("access_key")
    def _compute_partner_id(self):
        Partner = self.env["res.partner"]
        for record in self:
            key = record.access_key or ""
            if len(key) == 44:
                cnpj_digits = key[6:20]
                partner = Partner.search(
                    [("cnpj_cpf_stripped", "=", cnpj_digits)],
                    limit=1,
                )
                record.partner_id = partner
            else:
                record.partner_id = False

    def action_match_partner(self):
        """Re-run the partner matching logic"""
        self.sudo()._compute_partner_id()

    @api.depends("access_key", "company_id")
    def _compute_fiscal_document_id(self):
        """Link each inbox row to the fiscal document that shares its access key."""
        keys = [key for key in self.mapped("access_key") if key]
        grouped = {}
        if keys:
            matches = self.env["l10n_br_fiscal.document"].search(
                [("document_key", "in", keys)]
            )
            for document in matches:
                grouped.setdefault(
                    document.document_key, self.env["l10n_br_fiscal.document"]
                )
                grouped[document.document_key] |= document
        empty = self.env["l10n_br_fiscal.document"]
        for record in self:
            candidates = grouped.get(record.access_key, empty)
            record.fiscal_document_id = record._match_fiscal_document(candidates)

    def _match_fiscal_document(self, candidates):
        """Return the fiscal document imported from this inbox row.

        ``candidates`` already share this access key. The default keeps the
        document of the same company. A fiscal-type module overrides this
        when its match differs and may ignore ``candidates``.
        """
        self.ensure_one()
        same_company = candidates.filtered(
            lambda document, company=self.company_id: document.company_id == company
        )
        return (same_company or candidates)[:1]

    @api.depends("document_state", "access_key", "company_id")
    def _compute_utilization(self):
        for record in self:
            record.utilization = record._get_utilization()

    def _get_utilization(self):
        """Available, posted, or empty when the source cancelled it.

        A posted vendor bill is reported by ``dfe_utilization_from_bills``
        on the fiscal document when ``l10n_br_account`` is installed. This
        module does not depend on accounting. Codes ``2`` and ``3`` are
        the denied and cancelled situations shared by the NF-e and NFS-e
        inboxes.
        """
        self.ensure_one()
        if self.document_state in ("2", "3"):
            return False
        document = self.fiscal_document_id
        utilization = False
        if document and hasattr(document, "dfe_utilization_from_bills"):
            utilization = document.dfe_utilization_from_bills()
        return utilization or "available"

    def _search_utilization(self, operator, value):
        """Search the computed utilization, including values added later.

        The value is not stored. ``l10n_br_account`` and
        ``l10n_br_purchase_dfe`` change it, so the search follows
        ``_get_utilization`` instead of rebuilding each module's rule.
        """
        if operator == "in":
            domain = []
            for item in value:
                item_domain = self._search_utilization("=", item)
                domain = ["|"] + item_domain + domain if domain else item_domain
            return domain or [("id", "=", False)]
        if operator == "not in":
            return ["!"] + self._search_utilization("in", value)
        if operator not in ("=", "!="):
            return NotImplemented
        matched = self.search([]).filtered(
            lambda document, expected=value: document.utilization == expected
        )
        if operator == "!=":
            return [("id", "not in", matched.ids)]
        return [("id", "in", matched.ids)]

    def _search_fiscal_document_id(self, operator, value):
        """Inbox rows whose access key is already a fiscal document key."""
        if operator in ("=", "!=") and not value:
            key_operator = "not in" if operator == "=" else "in"
            return [("access_key", key_operator, self._imported_access_keys())]
        fiscal_documents = self.env["l10n_br_fiscal.document"]
        if operator in ("=", "in"):
            ids = value if operator == "in" else [value]
            keys = fiscal_documents.browse([item for item in ids if item]).mapped(
                "document_key"
            )
            return [("access_key", "in", keys)]
        if operator in ("!=", "not in"):
            ids = value if operator == "not in" else [value]
            keys = fiscal_documents.browse([item for item in ids if item]).mapped(
                "document_key"
            )
            return [("access_key", "not in", keys)]
        return NotImplemented

    def _imported_access_keys(self):
        return (
            self.env["l10n_br_fiscal.document"]
            .search([("document_key", "!=", False)])
            .mapped("document_key")
        )

    @api.depends("access_key", "company_id.vat")
    def _compute_is_own_document(self):
        for record in self:
            key = record.access_key or ""
            company_cnpj = re.sub("[^0-9]", "", record.company_id.vat or "")
            if len(key) == 44 and company_cnpj:
                record.is_own_document = key[6:20] == company_cnpj
            else:
                record.is_own_document = False

    @api.depends("document_state", "fiscal_type")
    def _compute_document_state_label(self):
        for record in self:
            record.document_state_label = record._get_document_state_label()

    def _get_document_state_label(self):
        """Human-readable label for ``document_state``.

        The raw code's meaning depends on the fiscal document type, so
        fiscal type specific modules (e.g. l10n_br_nfe_dfe) should
        override this to map their own status codes to readable text.
        Defaults to the raw code when no mapping is available.
        """
        self.ensure_one()
        return self.document_state

    @api.depends("dfe_ids.document_type_dfe", "document_state")
    def _compute_color_status(self):
        for record in self:
            if record.document_state in ("2", "3"):
                record.color_status = "muted"
                continue
            types = record.dfe_ids.mapped("document_type_dfe")
            if "complete" in types:
                record.color_status = "green"
            elif "summary" in types:
                record.color_status = "blue"
            else:
                record.color_status = False

    @api.depends("access_key")
    def _compute_display_name(self):
        for record in self:
            record.display_name = record.access_key

    def _update_metadata(self, vals, is_complete=False):
        """Update document metadata from parsed XML data.

        Complete payloads (is_complete=True) always overwrite.
        Summaries only write if no complete dfe exists yet.
        """
        if is_complete or not self.dfe_ids.filtered(
            lambda dfe: dfe.document_type_dfe == "complete"
        ):
            changes = {
                name: value for name, value in vals.items() if self[name] != value
            }
            if changes:
                self.sudo().write(vals)
                self._log_dfe_history("update", fields=changes)

    def _dfe_history_source(self):
        """Return the fiscal type label used as the capture source."""
        self.ensure_one()
        fiscal_type = dict(self._fields["fiscal_type"].selection).get(
            self.fiscal_type, self.fiscal_type
        )
        source = "ADN" if self.fiscal_type == "nfse" else "SEFAZ"
        return f"{source} ({fiscal_type})"

    def _dfe_history_state_label(self, state):
        """Return the display label for a document state."""
        self.ensure_one()
        if not state:
            return _("Empty")
        if state == self.document_state:
            return self._get_document_state_label()
        historical_record = self.new(
            {
                "access_key": self.access_key,
                "company_id": self.company_id.id,
                "fiscal_type": self.fiscal_type,
                "document_state": state,
            },
            origin=self,
        )
        return historical_record._get_document_state_label()

    def _dfe_is_cancel_event(self, dfe):
        """Whether this payload is the official cancellation of the note.

        NF-e and NFS-e extend this with their own event codes. A class
        attribute would keep only the last module loaded.
        """
        self.ensure_one()
        return False

    def _dfe_payload_log_values(self, dfe):
        """Return only payload details missing from the existing audit note."""
        self.ensure_one()
        notes = self.env["mail.message"].search(
            [("model", "=", self._name), ("res_id", "=", self.id)]
        )
        values = {}
        for field_name, label in (
            ("nsu", "NSU"),
            ("schema_type", "Schema"),
            ("event_type_dfe", "Event"),
        ):
            value = dfe[field_name]
            if not value or not notes:
                continue
            marker = f"<p>{label}: "
            if not any(
                marker in (note.body or "") and str(value) in (note.body or "")
                for note in notes
            ):
                values[field_name] = value
        return values

    def _log_dfe_payload_update(self, dfe, changes):
        """Record payload details filled after its initial receipt."""
        self.ensure_one()
        details = [Markup("<p>Source: %s</p>") % self._dfe_history_source()]
        if dfe.nsu:
            details.append(Markup("<p>NSU: %s</p>") % dfe.nsu)
        if changes.get("schema_type"):
            details.append(Markup("<p>Schema: %s</p>") % dfe.schema_type)
        if changes.get("event_type_dfe"):
            details.append(
                Markup("<p>Event: %s (%s)</p>")
                % (dfe.event_type_dfe_label, dfe.event_type_dfe)
            )
        title = _("DF-e payload metadata updated.")
        body = Markup("<p>%s</p>") % title + Markup("").join(details)
        self._message_log(body=body)

    def _dfe_import_already_logged(self, imported_document):
        """Whether this fiscal document's import is already in the history.

        The note title is translated, so the search uses the document link
        Odoo writes into the message body.
        """
        self.ensure_one()
        marker = (
            'data-oe-model="l10n_br_fiscal.document" '
            f'data-oe-id="{imported_document.id}"'
        )
        return self.env["mail.message"].search_count(
            [
                ("model", "=", self._name),
                ("res_id", "=", self.id),
                ("body", "ilike", marker),
            ],
            limit=1,
        )

    def _log_dfe_history(
        self, event, dfe=None, fields=None, imported_document=None, old_state=False
    ):
        """Log a lifecycle event without notifying inbox users."""
        self.ensure_one()
        details = [Markup("<p>Source: %s</p>") % self._dfe_history_source()]
        if dfe:
            if dfe.nsu:
                details.append(Markup("<p>NSU: %s</p>") % dfe.nsu)
            if dfe.schema_type:
                details.append(Markup("<p>Schema: %s</p>") % dfe.schema_type)
            if dfe.document_type_dfe == "event" and dfe.event_type_dfe:
                details.append(
                    Markup("<p>Event: %s (%s)</p>")
                    % (dfe.event_type_dfe_label, dfe.event_type_dfe)
                )
        if old_state is not False or event in ("cancel", "state"):
            old_label = self._dfe_history_state_label(old_state)
            new_label = self._dfe_history_state_label(self.document_state)
            details.append(Markup("<p>State: %s → %s</p>") % (old_label, new_label))
        if fields:
            details.append(
                Markup("<p>Updated fields: %s</p>")
                % ", ".join(self._fields[name].string for name in sorted(fields))
            )
        if imported_document:
            details.append(
                Markup("<p>Fiscal document: %s</p>")
                % imported_document._get_html_link()
            )
            if self._dfe_import_already_logged(imported_document):
                return
        titles = {
            "capture": _("Document captured from the official distribution service."),
            "complete": _("Complete XML received."),
            "summary": _("Document summary received."),
            "event": _("Official event received."),
            "update": _("Document metadata updated from the source."),
            "state": _("Document state updated from the source."),
            "import": _("Document imported into the fiscal system."),
            "cancel": _("Document officially cancelled at the source."),
        }
        body = Markup("<p>%s</p>") % titles[event] + Markup("").join(details)
        self._message_log(body=body)

    def _get_complete_dfe(self):
        """Return the first complete DFe record (if any)."""
        self.ensure_one()
        return self.dfe_ids.filtered(lambda d: d.document_type_dfe == "complete")[:1]

    def action_download_xml(self):
        self = self.sudo()
        self.ensure_one()
        complete_dfe = self._get_complete_dfe()
        if not complete_dfe:
            raise UserError(
                _("It is only possible to download XML when DF-e is completed.")
            )
        return complete_dfe.action_download_xml()

    def action_download_xmls_zip(self):
        """Download complete XMLs of selected documents as a zip file."""
        self = self.sudo()
        attachments = self.env["ir.attachment"]
        for doc in self:
            complete_dfe = doc._get_complete_dfe()
            if complete_dfe and complete_dfe.attachment_id:
                attachments |= complete_dfe.attachment_id
        if not attachments:
            raise UserError(_("No complete XML found in the selected documents."))

        buf = BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            for att in attachments:
                data = base64.b64decode(att.with_context(bin_size=False).datas or b"")
                if data:
                    zf.writestr(att.name or "unknown.xml", data)

        zip_attachment = self.env["ir.attachment"].create(
            {
                "name": "dfe_xmls.zip",
                "type": "binary",
                "datas": base64.b64encode(buf.getvalue()),
                "mimetype": "application/zip",
            }
        )
        return {
            "type": "ir.actions.act_url",
            "url": (
                f"/web/content/{zip_attachment.id}"
                f"/{zip_attachment.name}?download=true"
            ),
            "target": "self",
        }

    @api.depends("document_state", "access_key", "company_id", "fiscal_document_id")
    def _compute_import_block_reason(self):
        for record in self:
            record.import_block_reason = record._get_import_block_reason()

    def _get_import_block_reason(self):
        """Return why this inbox document cannot be imported.

        An authorized document with no vendor bill is available. A missing
        source state only blocks once the complete XML is already here.
        """
        self.ensure_one()
        state = self.document_state
        if state == "3":
            return _("This document was cancelled at the source.")
        if state == "2":
            return _("This document was denied at the source.")
        if state and state != "1":
            return _("Only an authorized document can be imported.")
        if state == "1" or self._has_complete_xml():
            if state != "1":
                return _("Only an authorized document can be imported.")
            return self._get_import_invoice_block_reason()
        return False

    def _has_complete_xml(self):
        self.ensure_one()
        complete = self._get_complete_dfe()
        return bool(complete and complete.attachment_id)

    def _same_company_fiscal_document(self):
        """Fiscal document of this company that shares the access key."""
        self.ensure_one()
        document = self.fiscal_document_id
        if document and document.company_id == self.company_id:
            return document
        if not self.access_key:
            return self.env["l10n_br_fiscal.document"]
        return self.env["l10n_br_fiscal.document"].search(
            [
                ("document_key", "=", self.access_key),
                ("company_id", "=", self.company_id.id),
            ],
            limit=1,
        )

    def _get_import_invoice_block_reason(self):
        """Block a document already posted or linked to a vendor bill.

        The bill lives on the fiscal document once accounting is installed.
        A cancelled bill does not keep the document unavailable.
        """
        self.ensure_one()
        document = self._same_company_fiscal_document()
        if not document or not hasattr(document, "_vendor_bill_import_block_reason"):
            return False
        return document._vendor_bill_import_block_reason()

    def _check_import_allowed(self):
        self.ensure_one()
        reason = self._get_import_block_reason()
        if reason:
            raise UserError(reason)

    def import_document(self):
        """Import the document into the fiscal system.

        Must be implemented by fiscal type specific modules
        (e.g., l10n_br_nfe_dfe for NF-e, l10n_br_cte_dfe for CT-e).
        """
        raise NotImplementedError(
            "import_document() must be implemented in fiscal type specific modules "
            "(e.g., l10n_br_nfe_dfe, l10n_br_cte_dfe)."
        )

    def make_pdf(self):
        """Generate a PDF representation of the document.

        Must be implemented by fiscal type specific modules
        (e.g., l10n_br_nfe_dfe for NF-e, l10n_br_cte_dfe for CT-e).
        """
        raise NotImplementedError(
            "make_pdf() must be implemented in fiscal type specific modules "
            "(e.g., l10n_br_nfe_dfe, l10n_br_cte_dfe)."
        )
