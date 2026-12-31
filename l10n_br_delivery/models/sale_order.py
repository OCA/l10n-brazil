# Copyright 2020 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = "sale.order"

    # A partir da v9 existe apenas o campo weight, que é referente ao
    # Peso Bruto/Gross Weight https://github.com/OCA/product-attribute/pull/894
    # Caso a implementação precise do Peso Liquido o modulo do link deve ser
    # considerado.
    # Esse modulo l10n_br_delivery é pensando para ter aderencia com o
    # product_net_weight (modulo link acima).
    amount_gross_weight = fields.Float(compute="_compute_amount_gross_weight")

    amount_volume = fields.Float(compute="_compute_amount_volume")

    # sale.order.incoterm foi removido no Odoo 17+ — o campo incoterm_id
    # eh fornecido pelo mixin l10n_br_fiscal.document.mixin.

    @api.depends("order_line")
    def _compute_delivery_state(self):
        for order in self:
            order.delivery_set = True if order.carrier_id else False

    def _l10n_br_freight_order(self):
        """The delivery cost goes to the order freight, not to a delivery line"""
        self.ensure_one()
        goods = self.order_line.filtered(
            lambda line: line.product_id
            and not line.is_delivery
            and line.product_id.type not in ("service", "combo")
        )
        return bool(self.fiscal_operation_id and goods)

    def _check_freight_not_invoiced(self):
        for order in self:
            invoices = order.sudo().invoice_ids.filtered(lambda m: m.state != "cancel")
            if any(invoices.mapped("amount_freight_value")):
                raise UserError(
                    _(
                        "The freight of %(order)s cannot change: it is already "
                        "invoiced.",
                        order=order.name,
                    )
                )

    def _l10n_br_set_freight(self, amount):
        for order in self:
            order.amount_freight_value = amount
            if order.delivery_costs == "line":
                order.delivery_costs = "total"
                order.amount_freight_value = amount
                order.delivery_costs = "line"

    def _create_delivery_line(self, carrier, price_unit):
        if not self._l10n_br_freight_order():
            return super()._create_delivery_line(carrier, price_unit)
        self._check_freight_not_invoiced()
        self._l10n_br_set_freight(price_unit)
        if not self.incoterm and self.company_id.incoterm_id:
            self.incoterm = self.company_id.incoterm_id
        return self.env["sale.order.line"]

    def _remove_delivery_line(self):
        orders = self.filtered(
            lambda o: o.carrier_id and not o.order_line.filtered("is_delivery")
        )
        orders.filtered("amount_freight_value")._check_freight_not_invoiced()
        orders.filtered("amount_freight_value")._l10n_br_set_freight(0.0)
        orders.carrier_id = False
        return super()._remove_delivery_line()

    def _compute_amount_total_without_delivery(self):
        total = super()._compute_amount_total_without_delivery()
        if self._l10n_br_freight_order():
            total -= self.amount_freight_value
        return total

    def _compute_amount_gross_weight(self):
        for record in self:
            amount_gross_weight = 0.0
            for line in record.order_line:
                amount_gross_weight += line.product_uom_qty * line.product_id.weight
            record.amount_gross_weight = amount_gross_weight

    def _compute_amount_volume(self):
        for record in self:
            amount_volume = 0.0
            for line in record.order_line:
                amount_volume += line.product_uom_qty * line.product_id.volume
            record.amount_volume = amount_volume
