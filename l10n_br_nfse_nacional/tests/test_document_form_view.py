# Copyright 2026 - TODAY, Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestNFSeNacionalDocumentFormView(TransactionCase):
    def test_number_invalidation_hidden_in_the_nfse_form_only(self):
        """The NFS-e has no number invalidation: the button is hidden in the
        NFS-e form only, the forms of the other documents are left untouched."""
        xpath = "//button[@name='action_document_invalidate']"
        nfse_form = self.env.ref("l10n_br_nfse.nfse_document_form_inherit")
        generic_form = self.env.ref("l10n_br_fiscal.document_form")
        nfse_button = etree.fromstring(nfse_form.get_combined_arch()).xpath(xpath)[0]
        generic_button = etree.fromstring(generic_form.get_combined_arch()).xpath(
            xpath
        )[0]
        self.assertEqual(nfse_button.get("invisible"), "1")
        self.assertNotEqual(generic_button.get("invisible"), "1")
        self.assertNotIn("'SE'", generic_button.get("invisible"))
