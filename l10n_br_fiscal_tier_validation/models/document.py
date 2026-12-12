# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from odoo import fields, models


class FiscalDocument(models.Model):
    _name = "l10n_br_fiscal.document"
    _inherit = ["l10n_br_fiscal.document", "tier.validation"]

    # Let base_tier_validation auto-inject the review buttons/label/widget into
    # the fiscal document form; see _get_tier_validation_readonly_domain for why
    # the form stays editable under review.
    _tier_validation_manual_config = False
    _state_field = "state_edoc"
    _state_from = ["em_digitacao"]
    # Confirming is the transition that leaves the review states; declaring it
    # lets the tier write() recognise it and block it (or auto-validate it for a
    # reviewer) while a review is pending, instead of freezing every write.
    _state_to = ["a_enviar"]

    fiscal_review = fields.Boolean(
        string="Requires Fiscal Review",
        copy=False,
        help="Set when the import degraded the document (a record was created "
        "on the fly, skipped or linked to a placeholder) and a fiscal manager "
        "must review it.",
    )

    def _get_tier_validation_readonly_domain(self):
        # A review on a fiscal document means "needs fixing", not "frozen": the
        # manager must be able to correct the data while the review is pending,
        # so no field is made read-only by the tier layer.
        return []

    def _check_allow_write_under_validation(self, vals):
        # Same on the server side: the import and the fix-up writes (fiscal
        # operation, issuer, lines, ...) must stay allowed while a review is
        # pending.
        return True

    def _spec_import_review(self, events):
        """Flag the imported document and the records created on the fly for a
        fiscal-manager review when the import degraded.

        Called by ``spec.mixin_import._spec_import_finalize`` right after an
        import. This module is not a dependency of the spec layer nor of the
        import wizard: the hook is found by name on the created document.
        """
        if not events:
            return
        self.fiscal_review = True
        # Lines whose product (or other business m2o) fell to a placeholder are
        # flagged for review too; the document tier definition aggregates them
        # (a line needing review makes the whole document need review).
        self.fiscal_line_ids._l10n_br_fiscal_flag_placeholders()
        for event in events:
            if event["kind"] != "created":
                continue
            model = self.env.get(event["model"])
            if model is None or "fiscal_review" not in model._fields:
                continue
            record = model.browse(event["res_id"])
            if record.exists():
                record.fiscal_review = True
        # ``need_validation`` has no ``@api.depends`` and is cached on first
        # access: drop the cache so it reflects the markers written just above.
        self.invalidate_recordset(["need_validation"])
        self.request_validation()
