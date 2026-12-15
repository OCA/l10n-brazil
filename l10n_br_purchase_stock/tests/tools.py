# Copyright (C) 2026-Today - Akretion (<http://www.akretion.com>).
# @author Magno Costa <magno.costa@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.fields import Command


def create_purchase_order(env, values, line_values=False):
    """Create a Purchase Order with the given lines.

    Created with the ORM instead of the Form because the Brazilian
    `fiscal_operation_id` is readonly in the Purchase form (it comes from
    the company, `purchase_fiscal_operation_id`), so the Form can not set
    it and the user only changes it through the field in the header.

    `line_values` uses the same dict shape as the other test helpers of the
    modules: `display_type`/`name` for Section/Note lines and
    `product_id`/`product_qty`/`price_unit` for the product ones.
    """
    order_line = []
    for value in line_values:
        if value.get("display_type"):
            line_vals = {
                "name": value.get("name"),
                "display_type": value.get("display_type"),
                # product_qty is required on purchase.order.line
                "product_qty": 0.0,
            }
        else:
            line_vals = {
                "product_id": value.get("product_id").id,
                "product_qty": value.get("product_qty"),
                "price_unit": value.get("price_unit"),
            }
        # The line Fiscal Operation is always the one of the Order: the field
        # default is the company Purchase Fiscal Operation and in an
        # International Order (without Fiscal Operation) it has to be cleared
        # on the lines too
        fiscal_operation = values.get("fiscal_operation_id")
        line_vals["fiscal_operation_id"] = (
            fiscal_operation.id if fiscal_operation else False
        )
        order_line.append(Command.create(line_vals))

    # Many2one fields receive the id: the purchase `create` writes some
    # values straight to the database and a recordset is not adaptable
    # (`can't adapt type 'res.company'`)
    order_vals = {
        key: value.id if getattr(value, "_name", False) else value
        for key, value in values.items()
    }
    order_vals["order_line"] = order_line

    return env["purchase.order"].create(order_vals)
