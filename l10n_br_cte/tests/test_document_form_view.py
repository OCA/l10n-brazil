# Copyright 2026 - TODAY, Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.tests.tools import assert_document_type_form


@tagged("post_install", "-at_install")
class TestCTeDocumentFormView(TransactionCase):
    def test_cte_form(self):
        """The CT-e are opened with the CT-e form, a primary view."""
        assert_document_type_form(
            self,
            "l10n_br_cte.cte_document_form_view",
            [
                "l10n_br_fiscal.document_57",
            ],
            "//page[@name='modais']",
            [
                "l10n_br_fiscal.cte_document_action",
                "l10n_br_cte.cte_document_action",
            ],
        )
