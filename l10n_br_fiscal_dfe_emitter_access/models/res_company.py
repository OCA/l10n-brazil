# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from markupsafe import Markup

from odoo import _, models


class ResCompany(models.Model):
    _inherit = "res.company"

    def _dfe_notify_users(self, new_documents, fiscal_type):
        """Notify opted-in users about issuers they are allowed to see."""
        self.ensure_one()
        third_party_docs = new_documents.filtered(lambda d: not d.is_own_document)
        if not third_party_docs:
            return

        users = (
            self.env["res.users"]
            .sudo()
            .search(
                [
                    ("dfe_notification", "=", True),
                    ("company_ids", "in", self.id),
                ]
            )
        )
        if not users:
            return

        action_xmlid = self._dfe_document_action_xmlid(fiscal_type)
        action = self.env.ref(action_xmlid, raise_if_not_found=False)
        action_url = (
            f"/web#action={action.id}"
            if action
            else "/web#model=l10n_br_fiscal_dfe.document"
        )

        company = self
        for user in users:
            visible_docs = user._dfe_visible_emitter_documents(third_party_docs)
            if not visible_docs:
                continue
            self = company.with_context(lang=user.lang or "pt_BR")
            # Since 17.0, message_notify escapes str bodies: build Markup
            body = Markup(
                _(
                    "<p>%(count)s new third-party DF-e document(s) found.</p>"
                    '<p><a href="%(url)s">View documents</a></p>'
                )
            ) % {"count": len(visible_docs), "url": action_url}
            self.env["mail.thread"].sudo().message_notify(
                partner_ids=user.partner_id.ids,
                body=body,
                model="res.company",
                res_id=company.id,
            )
