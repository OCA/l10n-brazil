# Copyright 2026 - TODAY, Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from unittest import mock

from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDocumentFormView(TransactionCase):
    """The electronic document modules define their form as a primary view:
    a document is opened with the form of its own type."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.document_model = cls.env["l10n_br_fiscal.document"]
        cls.generic_form = cls.env.ref("l10n_br_fiscal.document_form")
        # No module defines a form of its own for the model 01
        cls.document = cls.document_model.new(
            {"document_type_id": cls.env.ref("l10n_br_fiscal.document_01").id}
        )

    def _patch_form_views(self, form_views):
        return mock.patch.object(
            type(self.document_model),
            "_get_document_type_form_views",
            return_value=form_views,
        )

    def test_generic_form_is_the_default_form(self):
        """The forms of the document types never become the default form."""
        self.assertEqual(
            self.env["ir.ui.view"].default_view("l10n_br_fiscal.document", "form"),
            self.generic_form.id,
        )

    def test_document_without_form_of_its_own(self):
        self.assertFalse(self.document.get_formview_id())
        self.assertEqual(
            self.document.get_formview_action()["views"], [(False, "form")]
        )

    def test_document_opened_with_the_form_of_its_type(self):
        with self._patch_form_views({"01": "l10n_br_fiscal.document_form"}):
            self.assertEqual(self.document.get_formview_id(), self.generic_form.id)
            # several documents: the default form
            other_document = self.document_model.new(
                {"document_type_id": self.env.ref("l10n_br_fiscal.document_01").id}
            )
            self.assertFalse((self.document | other_document).get_formview_id())

    def test_form_view_of_an_uninstalled_module(self):
        with self._patch_form_views({"01": "l10n_br_fiscal.missing_form"}):
            self.assertFalse(self.document.get_formview_id())

    def test_locked_fiscal_data_is_readonly_in_the_generic_form(self):
        """Primary type forms inherit the lock from the generic form."""
        arch = etree.fromstring(
            self.document_model.get_view(self.generic_form.id, "form")["arch"]
        )
        self.assertTrue(arch.xpath("//field[@name='edoc_is_locked']"))
        for xpath in (
            "//group[@name='partner_info']",
            "//group[@name='document_numbers']",
            "//field[@name='fiscal_line_ids']",
            "//field[@name='document_related_ids']",
        ):
            nodes = arch.xpath(xpath)
            self.assertTrue(nodes, xpath)
            self.assertIn(
                "edoc_is_locked",
                nodes[0].get("attrs") or nodes[0].get("modifiers") or "",
            )

    def test_list_of_several_document_types(self):
        """The list of the actions showing several document types opens each
        document with the form of its own type."""
        list_view = self.env.ref("l10n_br_fiscal.document_tree_all_types")
        arch = etree.fromstring(
            self.document_model.get_view(list_view.id, "tree")["arch"]
        )
        self.assertEqual(arch.get("action"), "get_formview_action")
        self.assertEqual(arch.get("type"), "object")
        for action in (
            "document_all_action",
            "document_in_action",
            "document_out_action",
        ):
            self.assertEqual(
                self.env.ref(f"l10n_br_fiscal.{action}").view_id, list_view
            )
