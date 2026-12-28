# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class DfeDocument(models.Model):
    _inherit = "l10n_br_fiscal_dfe.document"

    def _match_fiscal_document(self, candidates):
        """Keep a typed key pending until this company imported the XML.

        Another company's document with the same key is not this import.
        """
        self.ensure_one()
        imported = candidates.filtered(
            lambda document, company=self.company_id: document.imported_document
            and document.company_id == company
        )
        return imported[:1]

    @staticmethod
    def _company_key_clauses(grouped):
        """One ``(company_id, access_key)`` clause per company, ORed together.

        The company is part of the match: another company may hold an
        imported document with the same access key, and its inbox row must
        not answer a search aimed at this company's document.
        """
        clauses = []
        for company_id, keys in grouped.items():
            clauses.append(
                [
                    "&",
                    ("company_id", "=", company_id),
                    ("access_key", "in", list(keys)),
                ]
            )
        domain = []
        if len(clauses) > 1:
            domain.extend(["|"] * (len(clauses) - 1))
        for clause in clauses:
            domain.extend(clause)
        return domain

    def _domain_matching_imported_documents(self):
        """Inbox rows whose company already imported that access key."""
        imported = self.env["l10n_br_fiscal.document"].search(
            [
                ("imported_document", "=", True),
                ("document_key", "!=", False),
            ]
        )
        if not imported:
            return [("id", "=", 0)]
        grouped = {}
        for document in imported:
            keys = grouped.setdefault(document.company_id.id, set())
            keys.add(document.document_key)
        return self._company_key_clauses(grouped)

    def _domain_matching_document_ids(self, ids):
        """Rows linked to those imported documents, keeping each company.

        Reducing a document to its bare access key would also select the
        inbox row of another company that shares that key.
        """
        documents = (
            self.env["l10n_br_fiscal.document"]
            .browse([item for item in ids if item])
            .filtered("imported_document")
        )
        grouped = {}
        for document in documents:
            keys = grouped.setdefault(document.company_id.id, set())
            if document.document_key:
                keys.add(document.document_key)
        return self._company_key_clauses(grouped)

    def _search_fiscal_document_id(self, operator, value):
        """Inbox rows linked to an imported fiscal document of the same company."""
        if operator in ("=", "!=") and not value:
            imported = self._domain_matching_imported_documents()
            if operator == "=":
                if imported == [("id", "=", 0)]:
                    return []
                return ["!"] + imported
            return imported
        if operator in ("=", "in", "!=", "not in"):
            ids = value if operator in ("in", "not in") else [value]
            domain = self._domain_matching_document_ids(ids)
            if operator in ("!=", "not in"):
                # Negate the whole match, not each clause: a row that shares
                # only the key of another company's document stays selected.
                return ["!"] + domain if domain else []
            # An empty domain matches every row. A positive search with no
            # imported document must match none.
            return domain or [("id", "=", 0)]
        return NotImplemented

    dfe_move_block_reason = fields.Char(
        compute="_compute_dfe_move_block_reason",
        help="Why this document cannot complete the vendor bill on screen. "
        "Empty when the import can proceed.",
    )
    dfe_move_is_preselected = fields.Boolean(
        compute="_compute_dfe_move_block_reason",
        help="True when this document is the one preselected on the vendor bill.",
    )
    dfe_move_show_import = fields.Boolean(
        compute="_compute_dfe_move_block_reason",
        help="True when the open vendor bill is a draft and this document "
        "can complete it.",
    )

    @api.depends(
        "document_state",
        "access_key",
        "company_id",
        "fiscal_document_id",
        "dfe_ids.document_type_dfe",
        "dfe_ids.attachment_id",
    )
    def _compute_dfe_move_block_reason(self):
        move = self.env["account.move"].browse(
            self.env.context.get("dfe_account_move_id")
        )[:1]
        preselected_id = self.env.context.get("dfe_preselected_id") or False
        draft_bill = bool(
            move and move.move_type == "in_invoice" and move.state == "draft"
        )
        for record in self:
            reason = record._get_dfe_move_block_reason(move)
            record.dfe_move_block_reason = reason
            record.dfe_move_is_preselected = bool(
                preselected_id and record.id == preselected_id and not reason
            )
            record.dfe_move_show_import = draft_bill and not reason

    def _get_dfe_move_block_reason(self, move=None):
        """Return why this document cannot complete ``move``.

        A draft bill already on screen is the target, so a shell of that
        bill is not a second use. Another vendor bill still blocks.
        """
        self.ensure_one()
        state = self.document_state
        if state == "3":
            return _("This document was cancelled at the source.")
        if state == "2":
            return _("This document was denied at the source.")
        if state and state != "1":
            return _("Only an authorized document can be imported.")
        if not self._has_complete_xml():
            return _("You can only import a vendor bill when the DF-e is completed.")
        if "manifestation_status" in self._fields and self.manifestation_status in (
            "desconhecido",
            "nao_realizado",
        ):
            return _(
                "This document cannot be imported because the recipient rejected it."
            )
        document = self._same_company_fiscal_document()
        if not document or not document.imported_document:
            return False
        bills = document.sudo().move_ids.filtered(
            lambda bill: bill.move_type in ("in_invoice", "in_refund")
            and bill.state != "cancel"
        )
        if move:
            bills = bills - move
        posted = bills.filtered(lambda bill: bill.state == "posted")
        if posted:
            return _("This document is already posted on a vendor bill.")
        if bills:
            return _("This document is already linked to %(bill)s.") % {
                "bill": bills[:1].display_name
            }
        return False

    def action_preview_pdf_for_move(self):
        """Open this document PDF from the vendor bill candidate list."""
        self.ensure_one()
        move = self.env["account.move"].browse(
            self.env.context.get("dfe_account_move_id")
        )
        if move:
            return move._preview_dfe_pdf(self)
        return self.make_pdf()

    def action_import_vendor_bill_for_move(self):
        """Complete the open draft vendor bill with this inbox document."""
        self.ensure_one()
        move = self.env["account.move"].browse(
            self.env.context.get("dfe_account_move_id")
        )
        if not move:
            raise UserError(_("Open the vendor bill to import this DF-e."))
        return move.action_import_dfe_document(self)
