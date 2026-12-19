# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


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
