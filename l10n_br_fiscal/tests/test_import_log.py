# Copyright 2026 Akretion
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).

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
        self.assertIn("product.product", html)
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
        self.assertIn("res.partner", html)
        self.assertIn("placeholder", html)
