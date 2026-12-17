# Copyright (C) 2009  Renato Lima - Akretion, Gabriel C. Stabel
# Copyright (C) 2012  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html


from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

from odoo.addons.l10n_br_fiscal.constants.fiscal import PIS_COFINS_SUNSET_DATE


class PurchaseOrder(models.Model):
    _name = "purchase.order"
    _inherit = [_name, "l10n_br_fiscal.document.mixin"]

    @api.model
    def _default_fiscal_operation(self):
        return self.env.company.purchase_fiscal_operation_id

    @api.model
    def _fiscal_operation_domain(self):
        domain = [
            ("state", "=", "approved"),
            ("fiscal_type", "in", ("purchase", "other", "purchase_refund")),
        ]
        return domain

    active_company_country_id = fields.Many2one(
        comodel_name="res.country",
        string="Active Company Country",
        default=lambda self: self.env.company.country_id,
    )

    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        readonly=True,
        states={"draft": [("readonly", False)]},
        default=_default_fiscal_operation,
        domain=lambda self: self._fiscal_operation_domain(),
    )

    comment_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.comment",
        relation="purchase_order_comment_rel",
        column1="purchase_id",
        column2="comment_id",
        string="Comments",
        compute="_compute_comment_ids",
        store=True,
    )

    @api.model
    def _get_view_cache_key(self, view_id=None, view_type="form", **options):
        """Separate cached views whose fiscal line edit mode differs."""
        key = super()._get_view_cache_key(view_id, view_type, **options)
        return key + (
            self.env.company.country_id.code == "BR",
            self.env.user.has_group("l10n_br_purchase.group_line_fiscal_detail"),
            bool(self.env.context.get("force_line_fiscal_detail")),
        )

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if self.env.company.country_id.code != "BR":
            return arch, view
        for tax_totals_node in arch.xpath(
            "//field[@name='tax_totals'][@widget='account-tax-totals-field']"
        ):
            tax_totals_node.set("attrs", "{'invisible': True}")
        if view_type == "form" and self.env.company.country_id.code == "BR":
            arch = self.env["purchase.order.line"].inject_fiscal_fields(arch)

        if view_type == "form" and (
            self.user_has_groups("l10n_br_purchase.group_line_fiscal_detail")
            or self.env.context.get("force_line_fiscal_detail")
        ):
            for sub_tree_node in arch.xpath("//field[@name='order_line']/tree"):
                sub_tree_node.attrib["editable"] = ""

        return arch, view

    @api.onchange("fiscal_operation_id")
    def _onchange_fiscal_operation_id(self):
        self.fiscal_position_id = self.fiscal_operation_id.fiscal_position_id

    @api.model
    def _get_fiscal_lines_field_name(self):
        return "order_line"

    def _prepare_invoice(self):
        self.ensure_one()
        invoice_vals = super()._prepare_invoice()
        if self.fiscal_operation_id:
            # O caso Brasil se caracteriza por ter a Operação Fiscal
            document_type_id = (
                self.order_line[0].fiscal_operation_line_id.document_type_id.id
                if self.order_line
                and self.order_line[0].fiscal_operation_line_id.document_type_id
                else (
                    self.fiscal_operation_id.document_type_ids[0].document_type_id.id
                    if self.fiscal_operation_id
                    and self.fiscal_operation_id.document_type_ids
                    else self.company_id.document_type_id.id
                )
            )
            invoice_vals.update(
                {
                    "ind_final": self.ind_final,
                    "fiscal_operation_id": self.fiscal_operation_id.id,
                    "document_type_id": document_type_id,
                }
            )
        return invoice_vals

    def _get_fiscal_partner(self):
        self.ensure_one()
        partner = super()._get_fiscal_partner()
        if partner.id != partner.address_get(["invoice"]).get("invoice"):
            partner = self.env["res.partner"].browse(
                partner.address_get(["invoice"]).get("invoice")
            )
        return partner

    def _has_pis_cofins_after_sunset(self):
        """True when any order line carries PIS/COFINS on or after the tax
        reform's sunset date. date_order is passed explicitly since
        purchase.order has no document_date field for the mixin to fall
        back on."""
        self.ensure_one()
        return any(
            line._has_pis_cofins_after_sunset(self.date_order)
            for line in self.order_line
            if line.fiscal_operation_line_id
        )

    def _check_pis_cofins_sunset_block(self):
        """Block confirming any purchase order carrying PIS/COFINS taxes
        after the tax reform's sunset date, when the company opts in
        (res.company.pis_cofins_sunset_block)."""
        for order in self:
            if (
                order.company_id.pis_cofins_sunset_block
                and order._has_pis_cofins_after_sunset()
            ):
                raise UserError(
                    _(
                        "Cannot confirm %(order)s: it has PIS/COFINS taxes dated "
                        'on or after %(date)s. Uncheck "%(setting)s" in the '
                        "fiscal settings to allow it.",
                        order=order.display_name,
                        date=format_date(self.env, PIS_COFINS_SUNSET_DATE),
                        setting=order.company_id._fields[
                            "pis_cofins_sunset_block"
                        ]._description_string(self.env),
                    )
                )

    def button_confirm(self):
        self._check_pis_cofins_sunset_block()
        return super().button_confirm()
