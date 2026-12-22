# Copyright 2026 - TODAY, Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from lxml import etree

from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.tests.tools import assert_document_type_form


@tagged("post_install", "-at_install")
class TestMDFeDocumentFormView(TransactionCase):
    def test_mdfe_form(self):
        """The MDF-e are opened with the MDF-e form, a primary view."""
        assert_document_type_form(
            self,
            "l10n_br_mdfe.mdfe_document_form_view",
            [
                "l10n_br_fiscal.document_58",
            ],
            "//field[@name='mdfe_modal']",
            [
                "l10n_br_mdfe.mdfe_document_action",
            ],
        )

    def test_correction_letter_hidden_in_the_mdfe_form_only(self):
        """The MDF-e has no correction letter: the button is hidden in the
        MDF-e form only, the forms of the other documents are left untouched."""
        xpath = "//button[@name='action_document_correction']"
        mdfe_form = self.env.ref("l10n_br_mdfe.mdfe_document_form_view")
        generic_form = self.env.ref("l10n_br_fiscal.document_form")
        mdfe_button = etree.fromstring(mdfe_form.get_combined_arch()).xpath(xpath)[0]
        generic_button = etree.fromstring(generic_form.get_combined_arch()).xpath(
            xpath
        )[0]
        self.assertEqual(mdfe_button.get("invisible"), "1")
        self.assertIn("state_edoc", generic_button.get("attrs"))
        self.assertIn("autorizada", generic_button.get("attrs"))
