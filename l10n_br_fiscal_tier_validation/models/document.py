# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo import _, models
from odoo.exceptions import ValidationError


class FiscalDocument(models.Model):
    _name = "l10n_br_fiscal.document"
    _inherit = ["l10n_br_fiscal.document", "tier.validation"]

    _tier_validation_manual_config = True
    _state_field = "state_edoc"
    _state_from = ["em_digitacao"]

    def action_document_confirm(self):
        """Block the fiscal confirmation of any document that still needs a
        review (for whatever reason: placeholders, unresolved master data...)."""
        for record in self:
            if record.need_validation:
                raise ValidationError(
                    _(
                        "This document needs a fiscal review before it can "
                        "be confirmed."
                    )
                )
        return super().action_document_confirm()

    def _spec_import_review(self, events):
        """Flag the imported document and the records created on the fly for a
        fiscal-manager review.

        Called by ``spec.mixin_import._spec_import_finalize`` right after an
        import. This module is not a dependency of the spec layer nor of the
        import wizard: the hook is found by name on the created document.
        """
        if not events:
            return
        # The document itself is under review when its import created or
        # skipped master data.
        self.request_validation()
        # Lines whose product (or other business m2o) fell to a placeholder are
        # flagged for review too; the document tier definition aggregates them
        # (a line needing review makes the whole document need review).
        self.fiscal_line_ids._l10n_br_fiscal_flag_placeholders()
        for event in events:
            if event["kind"] != "created":
                continue
            model = self.env.get(event["model"])
            if model is None or not hasattr(model, "request_validation"):
                continue
            record = model.browse(event["res_id"])
            if not record.exists():
                continue
            if "fiscal_review" in model._fields:
                record.fiscal_review = True
            record.request_validation()
