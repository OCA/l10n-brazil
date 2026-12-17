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

    def test_get_placeholder_defaults_to_false(self):
        mixin = self.env["spec.mixin_import"]
        # res.partner has no _spec_import_get_placeholder in this module, so the
        # generic hook must answer False (nothing to link to).
        self.assertFalse(mixin._spec_import_get_placeholder(self.env["res.partner"]))

    def test_warning_event_appends_message(self):
        events = []
        mixin = self.env["spec.mixin_import"]
        mixin.with_context(spec_import_events=events)._spec_import_warning(
            "PIS not linked"
        )
        self.assertEqual(
            events,
            [
                {
                    "model": False,
                    "kind": "warning",
                    "res_id": 0,
                    "message": "PIS not linked",
                }
            ],
        )

    def test_warning_is_ignored_on_dry_run_and_without_events(self):
        events = []
        mixin = self.env["spec.mixin_import"]
        mixin.with_context(spec_import_events=events, dry_run=True)._spec_import_warning(
            "PIS not linked"
        )
        self.assertEqual(events, [])
        # No spec_import_events in context: the call must be a no-op.
        mixin._spec_import_warning("PIS not linked")
