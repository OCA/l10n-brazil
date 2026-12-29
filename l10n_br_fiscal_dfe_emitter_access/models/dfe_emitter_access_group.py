# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models


class DfeEmitterAccessGroup(models.Model):
    _name = "l10n_br_fiscal_dfe.emitter.access.group"
    _description = "DF-e Emitter Access Group"
    _order = "name, id"

    name = fields.Char(required=True)
    user_ids = fields.Many2many(
        comodel_name="res.users",
        relation="l10n_br_fiscal_dfe_emitter_access_group_user_rel",
        column1="group_id",
        column2="user_id",
        string="Users",
        domain="[('share', '=', False)]",
        help="Members can see the issuers listed on this group. "
        "Issuers that are not listed on any group stay visible to everyone.",
    )
    group_ids = fields.Many2many(
        comodel_name="res.groups",
        relation="l10n_br_fiscal_dfe_emitter_access_group_groups_rel",
        column1="access_group_id",
        column2="gid",
        string="Groups",
        domain=lambda self: self._domain_group_ids(),
        help="Users in these groups can see the issuers listed on this "
        "access group. Implied groups are included, so a manager also "
        "matches a selected user group.",
    )
    line_ids = fields.One2many(
        comodel_name="l10n_br_fiscal_dfe.emitter.access",
        inverse_name="group_id",
        string="Issuers",
        help="Issuer partners or CNPJ/CPF values this group may see.",
    )

    @api.model
    def _domain_group_ids(self):
        hidden = self.env.ref(
            "base.module_category_hidden",
            raise_if_not_found=False,
        )
        if hidden:
            return [("category_id", "!=", hidden.id)]
        return []

    @api.model_create_multi
    def create(self, vals_list):
        records = super().create(vals_list)
        self.env.registry.clear_cache()
        return records

    def write(self, vals):
        result = super().write(vals)
        self.env.registry.clear_cache()
        return result

    def unlink(self):
        result = super().unlink()
        self.env.registry.clear_cache()
        return result
