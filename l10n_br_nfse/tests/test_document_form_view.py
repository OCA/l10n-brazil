# Copyright 2026 - TODAY, Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.tests.tools import assert_document_type_form


@tagged("post_install", "-at_install")
class TestNFSeDocumentFormView(TransactionCase):
    def test_nfse_form(self):
        """The NFS-e are opened with the NFS-e form, a primary view."""
        assert_document_type_form(
            self,
            "l10n_br_nfse.nfse_document_form_inherit",
            [
                "l10n_br_fiscal.document_SE",
            ],
            "//group[@name='nfse_info']",
            [
                "l10n_br_fiscal.nfse_document_action",
            ],
        )
