# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, fields, models
from odoo.exceptions import UserError


class AssistedAssessmentRequestDiscard(models.TransientModel):
    _name = "l10n_br_assisted_assessment.request.discard"
    _description = "Reason for discarding an assessment request"

    request_id = fields.Many2one(
        comodel_name="l10n_br_assisted_assessment.request",
        required=True,
        readonly=True,
    )
    # The manager types the reason after the wizard is opened.
    reason = fields.Text()

    def action_confirm(self):
        self.ensure_one()
        reason = (self.reason or "").strip()
        if not reason:
            raise UserError(_("Explain why this request is discarded."))
        self.request_id.action_discard(reason)
        return {"type": "ir.actions.act_window_close"}
