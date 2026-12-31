# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestOrderFreight(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.user.company_id
        cls.company.delivery_costs = "line"
        cls.company.incoterm_id = cls.env.ref("account.incoterm_CIF")
        cls.partner = cls.env.ref("l10n_br_base.res_partner_kmee")
        cls.product1 = cls.env.ref("product.product_delivery_01")
        cls.product2 = cls.env.ref("product.product_delivery_02")
        cls.carrier = cls.env.ref("l10n_br_delivery.test_br_delivery_carrier")
        cls.carrier.fixed_price = 10.0

    def _new_order(self, products=None):
        so_form = Form(self.env["sale.order"])
        so_form.partner_id = self.partner
        for product in products or (self.product1, self.product2):
            with so_form.order_line.new() as line:
                line.product_id = product
        order = so_form.save()
        order.incoterm = False
        return order

    def _new_carrier(self, **vals):
        product = self.carrier.product_id.copy()
        return self.carrier.copy(dict(vals, product_id=product.id))

    def test_remove_carrier_clears_order_freight(self):
        order = self._new_order()
        order.set_delivery_line(self.carrier, 10.0)
        self.assertFalse(order.order_line.filtered("is_delivery"))
        self.assertAlmostEqual(order.amount_freight_value, 10.0)
        order._remove_delivery_line()
        self.assertFalse(order.amount_freight_value)
        self.assertFalse(order.carrier_id)

    def test_service_order_gets_delivery_line(self):
        service = self.env["product.product"].create(
            {"name": "Service", "type": "service"}
        )
        order = self._new_order(products=service)
        order.set_delivery_line(self.carrier, 10.0)
        self.assertEqual(len(order.order_line.filtered("is_delivery")), 1)
        self.assertFalse(order.amount_freight_value)

    def test_rate_ignores_previous_freight(self):
        order = self._new_order()
        free_carrier = self._new_carrier(free_over=True, amount=order.amount_total + 5)
        order.set_delivery_line(self.carrier, 10.0)
        self.assertAlmostEqual(free_carrier.rate_shipment(order)["price"], 10.0)

    def test_change_carrier_of_confirmed_order(self):
        order = self._new_order()
        order.set_delivery_line(self.carrier, 10.0)
        order.action_confirm()
        express = self._new_carrier()
        order.set_delivery_line(express, 25.0)
        self.assertEqual(order.picking_ids.carrier_id, express)
        self.assertAlmostEqual(order.amount_freight_value, 25.0)

    def test_invoice_takes_freight_and_incoterm(self):
        order = self._new_order()
        order.set_delivery_line(self.carrier, 10.0)
        order.action_confirm()
        for move in order.picking_ids.move_ids:
            move.quantity = move.product_uom_qty
        order.picking_ids.button_validate()
        invoice = order._create_invoices()
        self.assertAlmostEqual(invoice.fiscal_document_id.amount_freight_value, 10.0)
        self.assertEqual(invoice.invoice_incoterm_id, self.company.incoterm_id)
        with self.assertRaises(UserError):
            order.set_delivery_line(self.carrier, 20.0)
