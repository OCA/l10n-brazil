# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


class DocumentImportWizard(models.TransientModel):
    _inherit = "l10n_br_fiscal.document.import.wizard"

    def _find_existing_document(self):
        """Reuse only an official imported document of this company.

        Another company's document with the same access key is not this
        import. A shell that only carries the key stays pending.
        """
        key = (self.document_key or "").replace(" ", "")
        document = self.env["l10n_br_fiscal.document"]
        if key and self.company_id:
            document = document.search(
                [
                    ("document_key", "=", key),
                    ("company_id", "=", self.company_id.id),
                    ("imported_document", "=", True),
                ],
                limit=1,
            )
        self.document_id = document
