# Copyright (C) 2020  Gabriel Cardoso de Faria <gabriel.cardoso@kmee.com.br>
# Copyright (C) 2021  Magno Costa - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import fields, models


class StockMove(models.Model):
    _inherit = "stock.move"

    def _compute_fiscal_operation_line_id(self):
        # Assigning the move to a picking recomputes its partner, and with it
        # the operation line: keep the one of the order line.
        result = super()._compute_fiscal_operation_line_id()
        for move in self:
            sale_line = move.sale_line_id
            if (
                sale_line.fiscal_operation_line_id
                and sale_line.fiscal_operation_id == move.fiscal_operation_id
            ):
                move.fiscal_operation_line_id = sale_line.fiscal_operation_line_id
        return result

    def _get_price_unit_invoice(self, inv_type, partner, qty=1):
        # sale_stock_picking_invoicing invoices a sale move at the price of the
        # order line, and l10n_br_stock_account at the cost price for outgoing
        # moves: which one wins depends on the order the modules were loaded.
        result = super()._get_price_unit_invoice(inv_type, partner, qty)
        move = fields.first(self)
        if move.sale_line_id and move.fiscal_operation_id:
            result = move.sale_line_id.price_unit
        return result

    def _get_new_picking_values(self):
        # IMPORTANTE: a sequencia de update dos dicionarios quando o
        # partner_shipping_id é diferente, o metodo do fiscal está
        # sobre escrevendo o partner_id e acaba criando um picking
        # sem o partner_id caso esse dict atualize o do super
        values = {}
        fiscal_operation = False
        if self.sale_line_id:
            if self.sale_line_id.order_id.fiscal_operation_id:
                fiscal_operation = self.sale_line_id.order_id.fiscal_operation_id
                values = self.sale_line_id.order_id._prepare_br_fiscal_dict()

        values.update(super()._get_new_picking_values())
        # self is a recordset, possibly with different fiscal operations
        # so we use the fiscal_operation from the SO for the picking:
        if fiscal_operation:
            values.update({"fiscal_operation_id": fiscal_operation.id})

        return values

    def _get_fiscal_partner(self):
        """
        Use partner_invoice_id if different from partner
        """
        self.ensure_one()
        partner = super()._get_fiscal_partner()
        if self.sale_line_id:
            if partner != self.sale_line_id.order_id.partner_invoice_id:
                partner = self.sale_line_id.order_id.partner_invoice_id
        return partner
