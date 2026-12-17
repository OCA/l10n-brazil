# Copyright (C) 2026 - TODAY Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _compute_l10n_latam_document_type(self):
        """Keep the fiscal document type authoritative with core l10n_br.

        Core l10n_br overrides this compute for debit notes. Its super chain
        reaches l10n_latam_invoice_document before l10n_br_account, whose
        fiscal mapping is therefore skipped. Reapply that optional mapping
        after the whole core chain when l10n_br_account is installed.
        """
        result = super()._compute_l10n_latam_document_type()
        if "l10n_br_fiscal.document" not in self.env or not hasattr(
            self, "_find_latam_document_type"
        ):
            return result
        for move in self.filtered(
            lambda move: (
                move.document_type_id
                and move.state == "draft"
                and not move.posted_before
            )
        ):
            latam_doc_type = self._find_latam_document_type(
                move.document_type_id, move.company_id
            )
            if latam_doc_type and move.l10n_latam_document_type_id != latam_doc_type:
                move.l10n_latam_document_type_id = latam_doc_type

        # A Brazilian company may still have a different fiscal country (the
        # generic chart used by tests does that). Core enables documents from
        # the company country but computes the available types from the fiscal
        # country, leaving the required field empty. Use the Brazilian types
        # as a fallback, consistently with _find_latam_document_type above.
        for move in self.filtered(
            lambda move: (
                move.l10n_latam_use_documents
                and not move.l10n_latam_document_type_id
                and move.state == "draft"
                and move.company_id.country_id.code == "BR"
                and move.is_invoice(include_receipts=True)
            )
        ):
            if move.move_type in ("out_refund", "in_refund"):
                internal_types = ["credit_note", "all"]
            elif move.debit_origin_id:
                internal_types = ["debit_note", "all"]
            else:
                internal_types = ["invoice", "debit_note", "all"]
            latam_doc_type = self.env["l10n_latam.document.type"].search(
                [
                    ("internal_type", "in", internal_types),
                    ("country_id", "=", move.company_id.country_id.id),
                    ("active", "=", True),
                ],
                order="sequence,id",
                limit=1,
            )
            if latam_doc_type:
                move.l10n_latam_document_type_id = latam_doc_type
        return result
