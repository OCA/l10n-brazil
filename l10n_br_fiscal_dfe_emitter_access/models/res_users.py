# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models


class ResUsers(models.Model):
    _inherit = "res.users"

    dfe_emitter_access_group_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal_dfe.emitter.access.group",
        relation="l10n_br_fiscal_dfe_emitter_access_group_user_rel",
        column1="user_id",
        column2="group_id",
        string="DF-e Access Groups",
        help="Access groups that allow this user to see the issuers listed on "
        "those groups. Issuers that are not listed on any group stay visible "
        "to every user of the allowed companies.",
    )

    @api.model_create_multi
    def create(self, vals_list):
        users = super().create(vals_list)
        if any("groups_id" in vals for vals in vals_list):
            self.env.registry.clear_cache()
        return users

    def write(self, vals):
        result = super().write(vals)
        if "groups_id" in vals:
            self.env.registry.clear_cache()
        return result

    def _dfe_restricted_emitter_vat_digits(self):
        """Issuer digits that are protected by at least one access group."""
        self.ensure_one()
        # Members can read only their own groups, but the rule must know
        # every protected issuer.
        lines = self.env["l10n_br_fiscal_dfe.emitter.access"].sudo().search([])
        return [vat for vat in lines.mapped("vat_digits") if vat]

    def _dfe_access_groups(self):
        """Access groups that grant this user the listed issuers."""
        self.ensure_one()
        user = self.sudo()
        return (
            self.env["l10n_br_fiscal_dfe.emitter.access.group"]
            .sudo()
            .search(
                [
                    "|",
                    ("user_ids", "in", user.id),
                    ("group_ids", "in", user.groups_id.ids),
                ]
            )
        )

    def _dfe_allowed_emitter_vat_digits(self):
        """Issuer digits this user may see among the protected issuers."""
        self.ensure_one()
        lines = self._dfe_access_groups().line_ids
        return [vat for vat in lines.mapped("vat_digits") if vat]

    def _dfe_visible_emitter_documents(self, documents):
        """Documents whose issuer this user may see.

        Issuers that are not listed on any access group stay visible. The
        filter uses the emitter rule alone, so opted-in users keep the
        previous notice when the issuer is unrestricted.
        """
        self.ensure_one()
        restricted = set(self._dfe_restricted_emitter_vat_digits())
        if not restricted:
            return documents
        allowed = set(self._dfe_allowed_emitter_vat_digits())
        return documents.filtered(
            lambda document: not document.emitter_vat_digits
            or document.emitter_vat_digits not in restricted
            or document.emitter_vat_digits in allowed
        )
