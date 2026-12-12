# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, models


class ResCompany(models.Model):
    _inherit = "res.company"

    @api.model
    def _dfe_count_pending_imports(self, fiscal_type):
        """Count complete inbox rows that this company has not imported yet.

        A key typed on a draft shell is not an import. Only
        ``imported_document`` of the current company clears the row.
        """
        complete_docs = self.env["l10n_br_fiscal_dfe.document"].search(
            [
                ("company_id", "=", self.env.company.id),
                ("fiscal_type", "=", fiscal_type),
                ("dfe_ids.document_type_dfe", "=", "complete"),
            ]
        )
        if not complete_docs:
            return 0
        imported_keys = set(
            self.env["l10n_br_fiscal.document"]
            .search(
                [
                    ("company_id", "=", self.env.company.id),
                    ("imported_document", "=", True),
                    ("document_key", "in", complete_docs.mapped("access_key")),
                ]
            )
            .mapped("document_key")
        )
        return len(
            complete_docs.filtered(lambda doc: doc.access_key not in imported_keys)
        )
