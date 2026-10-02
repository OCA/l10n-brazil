# Copyright (C) 2026-Today - Akretion (<http://www.akretion.com>).
# @author Magno Costa <magno.costa@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).


from odoo.fields import Command
from odoo.tests import tagged

from odoo.addons.l10n_br_stock_account.tests.common import TestBrPickingInvoicingCommon
from odoo.addons.l10n_br_stock_account.tests.tools import (
    create_br_journal_and_set_fiscal_ops,
)
from odoo.addons.sale_stock_picking_invoicing.tests.common import (
    TestSaleStockPickingInvoicingCommon,
)


@tagged("post_install", "-at_install")
class TestBRSaleStockPckInvCommon(
    TestSaleStockPickingInvoicingCommon, TestBrPickingInvoicingCommon
):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        create_br_journal_and_set_fiscal_ops(
            cls.env, cls.env.company, cls.env.ref("l10n_br_fiscal.fo_venda")
        )

        # Check field analytic_distribution. Reuse an existing root Plan:
        # creating one adds a dynamic analytic column and costs ~7.5 s
        # (measured); the distribution model only needs a Plan and an Account
        analytic_plan = cls.env["account.analytic.plan"].search(
            [("parent_id", "=", False)], limit=1
        )
        analytic_account = cls.env["account.analytic.account"].create(
            {"name": "default", "plan_id": analytic_plan.id}
        )
        cls.env["account.analytic.distribution.model"].create(
            {
                "product_id": cls.product_storable_1.id,
                "analytic_distribution": {str(analytic_account.id): 100},
                "company_id": cls.env.company.id,
            }
        )
        cls.analytic_account = analytic_account

        cls.sale_order_br_1 = cls._create_br_sale_order(
            cls.partner_br_stock_1,
            cls.partner_br_stock_1,
            cls.partner_br_stock_1,
            cls.so_line_product_1
            + cls.so_line_note
            + cls.so_line_section
            + cls.so_line_product_2,
        )

        cls.sale_order_br_2 = cls._create_br_sale_order(
            cls.partner_br_stock_1,
            cls.partner_br_stock_1,
            cls.partner_br_stock_1,
            cls.so_line_product_1
            + cls.so_line_note
            + cls.so_line_section
            + cls.so_line_product_2,
        )

        cls.sale_order_br_3 = cls._create_br_sale_order(
            cls.partner_br_stock_1,
            cls.partner_br_stock_1_delivery_address,
            cls.partner_br_stock_1,
            cls.so_line_product_1
            + cls.so_line_note
            + cls.so_line_section
            + cls.so_line_product_service,
        )

        cls.sale_order_br_4 = cls._create_br_sale_order(
            cls.partner_br_stock_1_delivery_address,
            cls.partner_br_stock_1_delivery_address,
            cls.partner_br_stock_1,
            cls.so_line_product_1
            + cls.so_line_note
            + cls.so_line_section
            + cls.so_line_product_2,
        )

        cls.sale_order_br_5 = cls._create_br_sale_order(
            cls.partner_br_stock_1_delivery_address,
            cls.partner_br_stock_1_delivery_address,
            cls.partner_br_stock_1_delivery_address,
            cls.so_line_product_1
            + cls.so_line_note
            + cls.so_line_section
            + cls.so_line_product_2,
        )

    @classmethod
    def _create_br_sale_order(
        cls, partner, partner_shipping, partner_invoice, sale_order_lines
    ):
        """Create a Sale Order with the Brazilian Fiscal Operation (Venda).

        Created with the ORM instead of the Form: the tests do not exercise
        the Sale Order form and the Form adds ~1.2 s per Order (measured).
        The Fiscal Operation, the manual additional data and the Fiscal
        Operation of the lines are set explicitly below.
        """
        fiscal_operation = cls.env.ref("l10n_br_fiscal.fo_venda")
        order_line = []
        for value in sale_order_lines:
            if value.get("display_type"):
                line_vals = {
                    "name": value["name"],
                    "display_type": value["display_type"],
                    "product_uom_qty": 0.0,
                }
            else:
                product = value["product_id"]
                line_vals = {
                    "product_id": product.id,
                    "name": product.display_name,
                    "product_uom": product.uom_id.id,
                    "product_uom_qty": value["product_uom_qty"],
                    "price_unit": product.lst_price,
                }
            order_line.append(Command.create(line_vals))
        order_vals = cls.so_vals | {
            "partner_id": partner.id,
            "partner_shipping_id": partner_shipping.id,
            "partner_invoice_id": partner_invoice.id,
            "order_line": order_line,
        }
        # Many2one fields receive the id: the create writes some values
        # straight to the database and a recordset is not adaptable
        order_vals = {
            key: value.id if getattr(value, "_name", False) else value
            for key, value in order_vals.items()
        }
        sale_order = cls.env["sale.order"].create(order_vals)
        sale_order.fiscal_operation_id = fiscal_operation
        sale_order.manual_customer_additional_data = "Manual Customer Additional Data"
        sale_order.manual_fiscal_additional_data = "Manual Fiscal Additional Data"
        for line in sale_order.order_line:
            line.fiscal_operation_id = fiscal_operation

        return sale_order
