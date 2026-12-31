# Copyright 2026 - TODAY, Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from lxml import etree

from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.tests.tools import assert_document_type_form


@tagged("post_install", "-at_install")
class TestNFeDocumentFormView(TransactionCase):
    def test_nfe_form(self):
        """The NF-e and NFC-e are opened with the NF-e form, a primary view."""
        assert_document_type_form(
            self,
            "l10n_br_nfe.nfe_document_form_inherit",
            [
                "l10n_br_fiscal.document_55",
                "l10n_br_fiscal.document_65",
            ],
            "//field[@name='nfe40_modFrete']",
            [
                "l10n_br_fiscal.nfe_document_action",
                "l10n_br_nfe.nfe_document_action",
            ],
        )

    def test_nfe_form_inherits_the_fiscal_lock(self):
        view = self.env.ref("l10n_br_nfe.nfe_document_form_inherit")
        arch = etree.fromstring(
            self.env["l10n_br_fiscal.document"].get_view(view.id, "form")["arch"]
        )
        self.assertTrue(arch.xpath("//field[@name='edoc_is_locked']"))
        lines = arch.xpath("//field[@name='fiscal_line_ids']")
        self.assertTrue(lines)
        self.assertIn(
            "edoc_is_locked",
            lines[0].get("attrs") or lines[0].get("modifiers") or "",
        )
