# Copyright (C) 2010  Renato Lima - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import fields, models


class Carrier(models.Model):
    _inherit = "delivery.carrier"

    antt_code = fields.Char(
        string="Codigo ANTT",
    )

    vehicle_ids = fields.One2many(
        comodel_name="l10n_br_delivery.carrier.vehicle",
        inverse_name="carrier_id",
        string="Vehicles",
    )

    def _get_price_available(self, order):
        # keep the order freight out of the rate, as the core does with delivery lines
        order = order.sudo()
        freight = 0.0
        if order._l10n_br_freight_order() and order.amount_freight_value:
            freight = self._compute_currency(
                order, order.amount_freight_value, "pricelist_to_company"
            )
        return super(
            Carrier, self.with_context(l10n_br_freight_to_exclude=freight)
        )._get_price_available(order)

    def _get_price_dict(self, total, *args, **kwargs):
        total -= self.env.context.get("l10n_br_freight_to_exclude", 0.0)
        return super()._get_price_dict(total, *args, **kwargs)
