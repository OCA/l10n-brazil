# Copyright (C) 2019  Renato Lima - Akretion <renato.lima@akretion.com.br>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from erpbrasil.base import misc
from lxml import etree

from odoo import api, fields, models
from odoo.exceptions import AccessError
from odoo.fields import Domain

from .. import tools


class DataAbstract(models.AbstractModel):
    """
    Abstract base model for fiscal master data in Brazilian localization.

    This model provides common structure and functionality for fiscal
    data entities (NCM, CFOP, CST, etc.). It includes:
    - Standard fields: `code`, `name`, `active`, and a computed
      `code_unmasked` (for searching codes without punctuation).
    - Default ordering by `code`.
    - Enhanced search: Modifies search views and `_name_search`
      to allow searching by `code`, `code_unmasked`, and `name`
      simultaneously.
    - Standardized display name format in `display_name`
      (`<code> - <name>`).
    - Permission control for archiving/unarchanging, restricted
      to users in 'l10n_br_fiscal.group_manager' group.
    """

    _name = "l10n_br_fiscal.data.abstract"
    _description = "Fiscal Data Abstract"
    _order = "code"

    code = fields.Char(required=True, index=True)

    name = fields.Text(required=True, index=True)

    code_unmasked = fields.Char(
        string="Unmasked Code", compute="_compute_code_unmasked", store=True, index=True
    )

    active = fields.Boolean(default=True)

    date_start = fields.Date(string="Start Date")

    date_end = fields.Date(string="End Date")

    _dt_end_greater_dt_start = models.Constraint(
        "check (date_end >= date_start)",
        "The end date must be greater than or equal to the start date.",
    )

    def action_archive(self):
        if not self.env.user.has_group("l10n_br_fiscal.group_manager"):
            raise AccessError(
                self.env._("You don't have permission to archive records.")
            )
        return super().action_archive()

    def action_unarchive(self):
        if not self.env.user.has_group("l10n_br_fiscal.group_manager"):
            raise AccessError(
                self.env._("You don't have permission to unarchive records.")
            )
        return super().action_unarchive()

    @api.model
    def _get_invalid_records(self):
        """Return active records whose validity window (date_start/date_end)
        does not include today."""
        today = fields.Date.context_today(self)
        active_records = self.search([("active", "=", True)])
        valid_records = self.search(
            [("active", "=", True)] + tools.date_validity_domain(today)
        )
        return active_records - valid_records

    @api.model
    def _expire_invalid_records(self):
        """Deactivate records that fell outside their date validity window."""
        invalid_records = self._get_invalid_records()
        if invalid_records:
            invalid_records.write({"active": False})

    @api.model
    def _cron_expire_fiscal_parametrization(self):
        """Daily cron entry point: deactivate fiscal master data outside
        their validity window, and mark expired fiscal operation lines and
        tax definitions.

        Iterates every concrete model that inherits from this abstract
        model (NCM, NBS, CFOP, CST, CEST, NBM, ...), including through the
        intermediate `data.product.abstract` / `data.ncm.nbs.abstract`
        abstractions.
        """
        abstract_class = self.pool["l10n_br_fiscal.data.abstract"]
        for model_name, model_class in self.pool.models.items():
            if model_class._abstract or model_class._transient:
                continue
            if not issubclass(model_class, abstract_class):
                continue
            self.env[model_name]._expire_invalid_records()

        self.env["l10n_br_fiscal.operation.line"]._expire_invalid_lines()
        self.env["l10n_br_fiscal.tax.definition"]._expire_invalid_definitions()

    @api.depends("code")
    def _compute_code_unmasked(self):
        for r in self:
            # TODO mask code and unmasck
            r.code_unmasked = misc.punctuation_rm(r.code)

    @api.model
    def get_view(self, view_id=None, view_type="form", **options):
        """
        Modify search view architecture to enhance 'code' field filtering.

        Intercept the search view definition, altering `filter_domain`
        for the 'code' field. This lets users search by raw 'code',
        'code_unmasked' (code without punctuation), or 'name' of the
        record when typing into the 'code' filter in the search panel.
        """

        model_view = super().get_view(view_id, view_type, **options)

        if view_type == "search":
            doc = etree.XML(model_view["arch"])
            for node in doc.xpath("//field[@name='code']"):
                node.set(
                    "filter_domain",
                    "['|', '|', ('code', 'ilike', self), "
                    "('code_unmasked', 'ilike', self + '%'),"
                    "('name', 'ilike', self + '%')]",
                )
            model_view["arch"] = etree.tostring(doc)

        return model_view

    @api.model
    def _search_display_name(self, operator, value):
        name = value or ""
        if operator == "ilike" and not (name or "").strip():
            return []
        elif operator in ("ilike", "like", "=", "=like", "=ilike"):
            return [
                "|",
                "|",
                ("name", operator, name),
                ("code", operator, name),
                ("code_unmasked", "ilike", name + "%"),
            ]
        elif operator in ("in", "not in"):
            # Odoo 19 turns ("many2one_field", "=", "code") into an "in"
            # search on the display name: keep matching on the code too
            aggregator = Domain.AND if operator == "not in" else Domain.OR
            return aggregator(
                [Domain("name", operator, value), Domain("code", operator, value)]
            )
        return super()._search_display_name(operator, value)

    @api.depends("name", "code")
    def _compute_display_name(self):
        def truncate(value, size=64):
            value = value or ""
            if len(value) > size:
                return f"{value[: size - 3]}..."
            return value

        for record in self:
            code = record.code or ""
            name = truncate(record.name)
            if self.env.context.get("show_code_only"):
                record.display_name = code
            else:
                record.display_name = f"{code} - {name}" if name else code
