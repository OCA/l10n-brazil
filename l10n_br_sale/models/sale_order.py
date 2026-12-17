# Copyright (C) 2009  Renato Lima - Akretion
# Copyright (C) 2012  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html
from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import format_date

from odoo.addons.l10n_br_fiscal.constants.fiscal import PIS_COFINS_SUNSET_DATE


class SaleOrder(models.Model):
    _name = "sale.order"
    _inherit = [_name, "l10n_br_fiscal.document.mixin"]

    @api.model
    def _default_fiscal_operation(self):
        return self.env.company.sale_fiscal_operation_id

    @api.model
    def _default_copy_note(self):
        return self.env.company.copy_note

    @api.model
    def _fiscal_operation_domain(self):
        domain = [
            ("fiscal_operation_type", "=", "out"),
            ("state", "=", "approved"),
            ("fiscal_type", "not ilike", "%refund%"),
        ]
        return domain

    company_country_id = fields.Many2one(related="company_id.country_id")

    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        readonly=True,
        states={"draft": [("readonly", False)]},
        default=_default_fiscal_operation,
        domain=lambda self: self._fiscal_operation_domain(),
    )

    ind_pres = fields.Selection(
        readonly=True,
        states={"draft": [("readonly", False)]},
    )

    copy_note = fields.Boolean(
        string="Copy Sale note on invoice",
        default=_default_copy_note,
    )

    discount_rate = fields.Float(
        string="Discount",
        readonly=True,
        states={"draft": [("readonly", False)], "sent": [("readonly", False)]},
    )

    comment_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.comment",
        relation="sale_order_comment_rel",
        column1="sale_id",
        column2="comment_id",
        string="Comments",
        compute="_compute_comment_ids",
        store=True,
    )

    @api.model
    def _get_fiscal_lines_field_name(self):
        return "order_line"

    @api.model
    def _get_view_cache_key(self, view_id=None, view_type="form", **options):
        """Separate cached views whose fiscal line edit mode differs."""
        key = super()._get_view_cache_key(view_id, view_type, **options)
        return key + (
            self.env.company.country_id.code == "BR",
            self.env.user.has_group("l10n_br_sale.group_line_fiscal_detail"),
            bool(self.env.context.get("force_line_fiscal_detail_edition")),
        )

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if self.env.company.country_id.code != "BR":
            return arch, view
        if view_type == "form" and self.env.company.country_id.code == "BR":
            arch = self.env["sale.order.line"].inject_fiscal_fields(arch)
        for tax_totals_node in arch.xpath(
            "//field[@name='tax_totals'][@widget='account-tax-totals-field']"
        ):
            tax_totals_node.set("attrs", "{'invisible': True}")

        if view_type == "form" and (
            self.user_has_groups("l10n_br_sale.group_line_fiscal_detail")
            or self.env.context.get("force_line_fiscal_detail_edition")
        ):
            for sub_tree_node in arch.xpath("//field[@name='order_line']/tree"):
                sub_tree_node.attrib["editable"] = ""

        return arch, view

    @api.onchange("fiscal_operation_id")
    def _onchange_fiscal_operation_id(self):
        if self.fiscal_operation_id:
            self.fiscal_position_id = self.fiscal_operation_id.fiscal_position_id
        else:
            # Caso de uso onde o Pedido foi criado com a Operação Fiscal tanto
            # no Pedido quanto na Linha, os metodo default podem preencher porém
            # o usuário decide que não deve ter Operação Fiscal e não gerar
            # Documento Fiscal, o caso pode ser visto nos Dados de Demonstração,
            # caso a Operação Fiscal seja apagada e o Pedido já tem linhas é
            # preciso apagar o campo na Linha, sem isso acontece um looping porque
            # ao apagar no Pedido o campo fica invisivel na Linha e quando está
            # visivel ele é requirido.
            for line in self.order_line:
                line.fiscal_operation_id = False

    def _get_invoiceable_lines(self, final=False):
        lines = super()._get_invoiceable_lines(final=final)
        if not self.fiscal_operation_id:
            # O caso Brasil se caracteriza por ter a Operação Fiscal
            return lines
        document_type_id = self._context.get("document_type_id")
        lines_with_fo_line = lines.filtered(lambda ln: ln.fiscal_operation_line_id)
        lines_doc_type = lines_with_fo_line.filtered(
            lambda ln: ln._get_fiscal_document_type().id == document_type_id
        )
        other_lines = lines.filtered(lambda ln: ln.is_downpayment or ln.display_type)
        lines_doc_type |= other_lines
        return lines_doc_type

    def _create_invoices(self, grouped=False, final=False, date=None):
        if not self.fiscal_operation_id:
            return super()._create_invoices(grouped=grouped, final=final, date=date)
        lines_with_fiscal_op_line = self.order_line.filtered(
            lambda ln: ln.fiscal_operation_line_id
        )
        document_types = {
            line._get_fiscal_document_type() for line in lines_with_fiscal_op_line
        }

        moves = self.env["account.move"]
        for document_type in document_types:
            # Um tipo de documento sem nada a faturar deve ser ignorado, e para
            # isso usamos a flag prevista pelo core: comparar a mensagem do
            # UserError nao funciona porque ela e traduzida.
            order = self.with_context(
                document_type_id=document_type.id,
                l10n_br_fiscal_active=True,
                raise_if_nothing_to_invoice=False,
            )
            moves |= super(SaleOrder, order)._create_invoices(
                grouped=grouped, final=final, date=date
            )

        if not moves and self._context.get("raise_if_nothing_to_invoice", True):
            raise UserError(self._nothing_to_invoice_error_message())

        return moves

    def _prepare_invoice(self):
        self.ensure_one()
        result = super()._prepare_invoice()
        if self._context.get("l10n_br_fiscal_active"):
            fiscal_values = self._prepare_br_fiscal_dict()
            # unlike super()._prepare_invoice(), prepare_fiscal_dict doesn't consider
            # partner_invoice_id, so we adjust the partner_id eventually:
            if fiscal_values.get("partner_id") != result.get("partner_id"):
                fiscal_values["partner_id"] = result.get("partner_id")
            result.update(fiscal_values)

            document_type_id = (
                self._context.get("document_type_id")
                or self.document_type_id.id
                or self.company_id.document_type_id.id
            )

            document_type = self.env["l10n_br_fiscal.document.type"].browse(
                document_type_id
            )

            if document_type:
                result["document_type_id"] = document_type_id
                document_serie = document_type.get_document_serie(
                    self.company_id, self.fiscal_operation_id
                )
                if document_serie:
                    result["document_serie_id"] = document_serie.id

            if self.fiscal_operation_id.journal_id:
                result["journal_id"] = self.fiscal_operation_id.journal_id.id

        return result

    def _get_fiscal_partner(self):
        self.ensure_one()
        partner = super()._get_fiscal_partner()
        # Caso Vendas, a prioridade é do campo informado pelo usuário, quando
        # o Partner tem um contato definido como Tipo Invoice o campo
        # partner_invoice_id é preenchido com esse valor automaticamente
        if partner != self.partner_invoice_id:
            partner = self.partner_invoice_id

        return partner

    def _has_pis_cofins_after_sunset(self):
        """True when any order line carries PIS/COFINS on or after the tax
        reform's sunset date. date_order is passed explicitly since
        sale.order has no document_date field for the mixin to fall back
        on."""
        self.ensure_one()
        return any(
            line._has_pis_cofins_after_sunset(self.date_order)
            for line in self.order_line
            if line.fiscal_operation_line_id
        )

    def _check_pis_cofins_sunset_block(self):
        """Block confirming any sale order carrying PIS/COFINS taxes after
        the tax reform's sunset date, when the company opts in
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

    def action_confirm(self):
        self._check_pis_cofins_sunset_block()
        return super().action_confirm()
