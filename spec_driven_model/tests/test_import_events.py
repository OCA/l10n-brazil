# Copyright 2026 Akretion
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).

from odoo.tests.common import TransactionCase


class TestSpecImportEvents(TransactionCase):
    def test_record_event_appends_to_context_list(self):
        events = []
        mixin = self.env["spec.mixin_import"]
        mixin.with_context(spec_import_events=events)._spec_import_record_event(
            self.env["res.partner"], "created", 42, {}
        )
        self.assertEqual(
            events,
            [{"model": "res.partner", "kind": "created", "res_id": 42}],
        )

    def test_record_event_is_ignored_on_dry_run(self):
        events = []
        mixin = self.env["spec.mixin_import"]
        mixin.with_context(
            spec_import_events=events, dry_run=True
        )._spec_import_record_event(
            self.env["res.partner"], "created", 42, {}
        )
        self.assertEqual(events, [])

    def test_skipped_event_resets_res_id(self):
        events = []
        mixin = self.env["spec.mixin_import"]
        mixin.with_context(spec_import_events=events)._spec_import_record_event(
            self.env["res.partner"], "skipped", False, {}
        )
        self.assertEqual(
            events,
            [{"model": "res.partner", "kind": "skipped", "res_id": 0}],
        )
