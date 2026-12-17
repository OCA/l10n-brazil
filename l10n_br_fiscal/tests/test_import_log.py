# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo.tests.common import TransactionCase


class TestFiscalDocumentImportLog(TransactionCase):
    def test_audit_html_links_created_and_lists_skipped(self):
        document = self.env["l10n_br_fiscal.document"].new({})
        product = self.env["product.product"].search([], limit=1)
        events = [
            {"model": "product.product", "kind": "created", "res_id": product.id},
            {"model": "uom.uom", "kind": "skipped", "res_id": 0},
        ]
        html = document._spec_import_audit_html(events)
        self.assertIn(product.display_name, html)
        self.assertIn("view_type=form", html)
        self.assertIn("Not created", html)
        self.assertIn("uom.uom", html)

    def test_audit_html_is_empty_without_events(self):
        document = self.env["l10n_br_fiscal.document"].new({})
        self.assertFalse(document._spec_import_audit_html([]))

    def test_audit_html_renders_placeholder(self):
        document = self.env["l10n_br_fiscal.document"].new({})
        partner = self.env["res.partner"].search([], limit=1)
        events = [
            {"model": "res.partner", "kind": "placeholder", "res_id": partner.id},
        ]
        html = document._spec_import_audit_html(events)
        self.assertIn(partner.display_name, html)
        self.assertIn("placeholder", html)

    def test_audit_html_escapes_display_name(self):
        document = self.env["l10n_br_fiscal.document"].new({})
        partner = self.env["res.partner"].create(
            {"name": "A & B <script>alert(1)</script>"}
        )
        events = [
            {"model": "res.partner", "kind": "created", "res_id": partner.id},
        ]
        html = document._spec_import_audit_html(events)
        self.assertNotIn("<script>", html)
        self.assertIn("&lt;script&gt;", html)

    def test_placeholder_product_resolves_to_variant(self):
        # Would have caught B4: the archived placeholder template must still
        # resolve to its variant through active_test=False.
        placeholder_id = self.env["product.product"]._spec_import_placeholder_id()
        self.assertTrue(placeholder_id)
        self.assertTrue(self.env["product.product"].browse(placeholder_id).exists())

    def test_audit_html_renders_warning_and_escapes_it(self):
        document = self.env["l10n_br_fiscal.document"].new({})
        events = [
            {
                "model": False,
                "kind": "warning",
                "res_id": 0,
                "message": "item 1: PIS not linked <fix me>",
            },
        ]
        html = document._spec_import_audit_html(events)
        self.assertIn("Warning", html)
        self.assertIn("PIS not linked", html)
        self.assertNotIn("<fix me>", html)
        self.assertIn("&lt;fix me&gt;", html)
