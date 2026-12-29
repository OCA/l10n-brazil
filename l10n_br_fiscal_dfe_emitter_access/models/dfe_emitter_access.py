# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.sql import column_exists, table_exists

from ..tools.vat import vat_digits


class DfeEmitterAccess(models.Model):
    _name = "l10n_br_fiscal_dfe.emitter.access"
    _description = "DF-e Emitter Access"
    _rec_name = "vat"
    _order = "vat_digits, id"

    group_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.emitter.access.group",
        required=True,
        ondelete="cascade",
        index=True,
    )
    partner_id = fields.Many2one(
        comodel_name="res.partner",
        string="Partner",
        help="Optional partner used to fill the issuer CNPJ or CPF.",
    )
    vat = fields.Char(
        string="CNPJ/CPF",
        required=True,
        help="Issuer CNPJ or CPF, with or without punctuation.",
    )
    vat_digits = fields.Char(
        compute="_compute_vat_digits",
        store=True,
        index=True,
    )

    def _auto_init(self):
        # The installed table still stores one user per line. The module
        # version is not bumped, so a versioned migration would not run.
        self._migrate_user_lines_to_groups()
        return super()._auto_init()

    def _migrate_user_lines_to_groups(self):
        """Move legacy per-user issuer lines into one access group per user."""
        cr = self.env.cr
        if not table_exists(cr, self._table) or not column_exists(
            cr, self._table, "user_id"
        ):
            return
        if not table_exists(cr, "l10n_br_fiscal_dfe_emitter_access_group"):
            return
        if not column_exists(cr, self._table, "group_id"):
            cr.execute(
                """
                ALTER TABLE l10n_br_fiscal_dfe_emitter_access
                ADD COLUMN group_id integer
                """
            )
        cr.execute(
            """
            SELECT DISTINCT line.user_id, users.login
            FROM l10n_br_fiscal_dfe_emitter_access AS line
            JOIN res_users AS users ON users.id = line.user_id
            WHERE line.user_id IS NOT NULL
              AND line.group_id IS NULL
            """
        )
        for user_id, login in cr.fetchall():
            cr.execute(
                """
                INSERT INTO l10n_br_fiscal_dfe_emitter_access_group
                    (name, create_uid, write_uid, create_date, write_date)
                VALUES (%s, 1, 1, NOW() AT TIME ZONE 'UTC', NOW() AT TIME ZONE 'UTC')
                RETURNING id
                """,
                (login,),
            )
            group_id = cr.fetchone()[0]
            cr.execute(
                """
                INSERT INTO l10n_br_fiscal_dfe_emitter_access_group_user_rel
                    (group_id, user_id)
                VALUES (%s, %s)
                ON CONFLICT DO NOTHING
                """,
                (group_id, user_id),
            )
            cr.execute(
                """
                UPDATE l10n_br_fiscal_dfe_emitter_access
                SET group_id = %s
                WHERE user_id = %s
                  AND group_id IS NULL
                """,
                (group_id, user_id),
            )
        cr.execute("ALTER TABLE l10n_br_fiscal_dfe_emitter_access DROP COLUMN user_id")

    @api.depends("vat")
    def _compute_vat_digits(self):
        for record in self:
            record.vat_digits = vat_digits(record.vat)

    @api.onchange("partner_id")
    def _onchange_partner_id(self):
        if self.partner_id and not self.vat:
            self.vat = self._partner_vat(self.partner_id)

    @api.model
    def _partner_vat(self, partner):
        if "cnpj_cpf_stripped" in partner._fields and partner.cnpj_cpf_stripped:
            return partner.cnpj_cpf_stripped
        return partner.vat

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            if not vals.get("vat") and vals.get("partner_id"):
                partner = self.env["res.partner"].browse(vals["partner_id"])
                vals["vat"] = self._partner_vat(partner)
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

    @api.constrains("vat_digits")
    def _check_vat_digits(self):
        for record in self:
            if len(record.vat_digits or "") not in (11, 14):
                raise ValidationError(
                    _("Enter a valid issuer CPF (11 digits) or CNPJ (14 digits).")
                )

    @api.constrains("group_id", "vat_digits")
    def _check_unique_group_vat(self):
        for record in self:
            duplicate = self.search_count(
                [
                    ("id", "!=", record.id),
                    ("group_id", "=", record.group_id.id),
                    ("vat_digits", "=", record.vat_digits),
                ]
            )
            if duplicate:
                raise ValidationError(
                    _("This issuer CNPJ/CPF is already allowed for the group.")
                )
