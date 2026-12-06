# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestImportExtra(TransactionCase):
    # TODO: import the NF3e and NFAg fixtures (tests/fixtures/) through
    # l10n_br_fiscal.document.import.wizard and assert:
    #   - document_type_id.code, imported_document, issuer, state_edoc
    #   - document_key/number/serie, partner resolution
    #   - extra fields (consumption_class_code, ...) on NF3e
    #   - line mapping (name/quantity/price_unit/classification_code/CFOP
    #     counterpart/declared tax values survive, amounts compute)
    #   - re-import of the same key is idempotent (finds existing document)
    # When l10n_br_account is installed, also assert import_fiscal_document
    # builds a valid account.move from the imported document (loose dep:
    # gate on hasattr(self.env["account.move"], "import_fiscal_document")).
    pass
