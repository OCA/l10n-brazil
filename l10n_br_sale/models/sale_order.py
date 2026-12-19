# Copyright (C) 2009  Renato Lima - Akretion
# Copyright (C) 2012  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html
from odoo import Command, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class SaleOrder(models.Model):
    _name = "sale.order"
    _inherit = [_name, "l10n_br_fiscal.document.mixin"]

    @api.depends(
        "order_line.fiscal_amount_untaxed",
        "order_line.fiscal_amount_tax",
        "order_line.fiscal_amount_total",
    )
    def _compute_amounts(self):
        """
        Use fiscal line amounts for Brazilian sales orders.
        """
        result = super()._compute_amounts()
        for order in self.filtered("fiscal_operation_id"):
            lines = order.order_line
            order.amount_untaxed = sum(lines.mapped("fiscal_amount_untaxed"))
            order.amount_tax = sum(lines.mapped("fiscal_amount_tax"))
            order.amount_total = sum(lines.mapped("fiscal_amount_total"))
        return result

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
        default=_default_fiscal_operation,
        domain=lambda self: self._fiscal_operation_domain(),
    )

    ind_pres = fields.Selection(
        readonly=True,
    )

    copy_note = fields.Boolean(
        string="Copy Sale note on invoice",
        default=_default_copy_note,
    )

    discount_rate = fields.Float(
        string="Discount",
        readonly=True,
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
        is_br = self.env.company.country_id.code == "BR"
        if view_type != "form" or not is_br:
            return key + (is_br,)
        return key + (
            is_br,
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
            tax_totals_node.set("invisible", "1")

        if view_type == "form" and (
            self.env.user.has_group("l10n_br_sale.group_line_fiscal_detail")
            or self.env.context.get("force_line_fiscal_detail_edition")
        ):
            for sub_tree_node in arch.xpath("//field[@name='order_line']/list"):
                sub_tree_node.attrib["editable"] = ""

        return arch, view

    @api.onchange("fiscal_operation_id")
    def _onchange_fiscal_operation_id(self):
        if self.fiscal_operation_id:
            self.fiscal_position_id = (
                self.fiscal_operation_id.fiscal_position_id
                or self.env["account.fiscal.position"]
                .with_company(self.company_id)
                ._get_fiscal_position(self.partner_id, self.partner_shipping_id)
            )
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
        final = final or self.env.context.get("l10n_br_deduct_down_payments", False)
        lines = super()._get_invoiceable_lines(final=final)
        if not self.fiscal_operation_id:
            # O caso Brasil se caracteriza por ter a Operação Fiscal
            return lines
        split_key = self._context.get("document_split_key")
        if not split_key and self._context.get("document_type_id"):
            # callers that still pass only the document type
            split_key = (self._context["document_type_id"],)
        lines_with_fo_line = lines.filtered(lambda ln: ln.fiscal_operation_line_id)
        lines_doc_type = lines_with_fo_line.filtered(
            lambda ln: ln._get_document_split_key()[: len(split_key or ())] == split_key
        )
        other_lines = lines.filtered(lambda ln: ln.is_downpayment or ln.display_type)
        if split_key and not lines_doc_type:
            # Nothing of this fiscal document to invoice: the deduction of a
            # down payment is capped by the goods of the invoice, so it would
            # leave an empty invoice.
            other_lines = other_lines.filtered("display_type")
        lines_doc_type |= other_lines
        return lines_doc_type

    def _l10n_br_only_deducts_down_payments(self):
        """Down payments to deduct and no returned goods to credit: the final
        flag only matters for the down payments then."""
        lines = self.order_line.filtered(lambda ln: not ln.display_type)
        precision = self.env["decimal.precision"].precision_get(
            "Product Unit of Measure"
        )

        def negative(line):
            return float_compare(line.qty_to_invoice, 0.0, precision) < 0

        down_payments = lines.filtered("is_downpayment")
        return any(negative(ln) for ln in down_payments) and not any(
            negative(ln) for ln in lines - down_payments
        )

    def _create_invoices(self, grouped=False, final=False, date=None):
        if not self.fiscal_operation_id:
            return super()._create_invoices(grouped=grouped, final=final, date=date)
        lines_with_fiscal_op_line = self.order_line.filtered(
            lambda ln: ln.fiscal_operation_line_id
        )
        # one invoice per fiscal document key
        split_keys = []
        for line in lines_with_fiscal_op_line:
            split_key = line._get_document_split_key()
            if split_key not in split_keys:
                split_keys.append(split_key)

        moves = self.env["account.move"]
        for split_key in split_keys:
            # Um tipo de documento sem nada a faturar deve ser ignorado, e para
            # isso usamos a flag prevista pelo core: comparar a mensagem do
            # UserError nao funciona porque ela e traduzida.
            order = self.with_context(
                document_type_id=split_key[0],
                document_split_key=split_key,
                l10n_br_fiscal_active=True,
                raise_if_nothing_to_invoice=False,
            )
            if final and self._l10n_br_only_deducts_down_payments():
                # The standard final invoice spreads the difference between the
                # deduction and the down payment on the taxes and the payable,
                # as a rounding fix for down payments with taxes. A Brazilian
                # down payment has no taxes, and a capped deduction (see
                # account.move#_cap_financial_only_deductions) is not a
                # rounding difference: the down payment lines are invoiced
                # without that fix.
                order = order.with_context(l10n_br_deduct_down_payments=True)
                moves |= super(SaleOrder, order)._create_invoices(
                    grouped=grouped, final=False, date=date
                )
                continue
            moves |= super(SaleOrder, order)._create_invoices(
                grouped=grouped, final=final, date=date
            )

        if not moves and self._context.get("raise_if_nothing_to_invoice", True):
            raise UserError(self._nothing_to_invoice_error_message())

        return moves

    def _create_simple_billing(self, operation):
        """Simple billing of a sale for future delivery: one fiscal document,
        under the given fiscal operation (CFOP x.922, with financial and
        without stock), with the goods ordered and not billed yet. The goods
        are invoiced later by the delivery, under the operation of the order,
        and only the delivery counts as invoiced (see
        sale.order.line#_compute_qty_invoiced)."""
        self.ensure_one()
        precision = self.env["decimal.precision"].precision_get(
            "Product Unit of Measure"
        )
        to_bill = []
        for line in self.order_line:
            if line.display_type or line.is_downpayment:
                continue
            qty = line.product_uom_qty - line._get_simple_billing_qty()
            if float_compare(qty, 0.0, precision_digits=precision) > 0:
                to_bill.append((line, qty))
        if not to_bill:
            raise UserError(
                self.env._(
                    "Every product of the order %(order)s has already been "
                    "billed in advance.",
                    order=self.display_name,
                )
            )
        fiscal_values = to_bill[0][0]._prepare_operation_fiscal_values(operation)
        operation_line = self.env["l10n_br_fiscal.operation.line"].browse(
            fiscal_values["fiscal_operation_line_id"]
        )
        document_type = operation_line.get_document_type(self.company_id)
        order = self.with_company(self.company_id).with_context(
            l10n_br_fiscal_active=True,
            document_type_id=document_type.id,
            l10n_br_simple_billing_operation=operation,
        )
        invoice_vals = order._prepare_invoice()
        invoice_vals["fiscal_operation_id"] = operation.id
        document_serie = document_type.get_document_serie(self.company_id, operation)
        if document_serie:
            invoice_vals["document_serie_id"] = document_serie.id
        if operation.journal_id:
            invoice_vals["journal_id"] = operation.journal_id.id
        invoice_vals["invoice_line_ids"] = [
            Command.create(
                line.with_context(
                    l10n_br_simple_billing_operation=operation
                )._prepare_invoice_line(quantity=qty, sequence=sequence)
            )
            for sequence, (line, qty) in enumerate(to_bill, start=1)
        ]
        invoice = order._create_account_invoices([invoice_vals], final=False)
        invoice.message_post_with_source(
            "mail.message_origin_link",
            render_values={"self": invoice, "origin": self},
            subtype_xmlid="mail.mt_note",
        )
        return invoice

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

            document_type_id = self._context.get("document_type_id")
            if not document_type_id:
                # Quando ocorre esse caso? Os Testes não estão passando aqui
                document_type_id = self.company_id.document_type_id.id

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
