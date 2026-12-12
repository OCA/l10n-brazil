# Copyright 2020 KMEE
# Copyright (C) 2021-Today - Akretion (<http://www.akretion.com>).
# @author Magno Costa <magno.costa@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import tagged

from odoo.addons.l10n_br_stock_account.tests.tools import (
    create_br_journal_and_set_fiscal_ops,
)
from odoo.addons.stock_picking_invoicing.tests.tools import (
    create_with_form_inv_onshipping,
    create_with_form_return_picking,
)

from .common import TestBRSaleStockPckInvCommon


@tagged("post_install", "-at_install")
class TestSaleStock(TestBRSaleStockPckInvCommon):
    """Test the l10n_br_sale_stock module.
    The parent classes create the company used by the tests (company_1_data)
    and all the data they need -- partners, products, fiscal operations and
    chart of accounts -- so the tests are independent from demo data.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

    def test_01_sale_stock_invoicing_and_return(self):
        """Invoice created from the Sale Order Picking and its return.
        The Invoice is created from the Picking by the Wizard (the Brazilian
        case needs to generate the Fiscal Document) and the Invoice Lines are
        linked to the Sale Order Lines. Then the Order return is made
        (out_refund), which receives the return Fiscal Operation ("Sale
        Return", see `run_picking_devolution`) and also needs to be created
        with the Fiscal Document and with a value.
        """
        # 1) Order Picking and the Invoice created from it
        so = self.sale_order_br_1
        so.action_confirm()
        self.assertTrue(
            so.picking_ids,
            'Sale Stock: no picking created for "invoice on '
            'delivery" storable products',
        )
        self.assertEqual(len(so.picking_ids), 1)
        so.picking_ids.set_to_be_invoiced()
        picking = so.picking_ids
        # Only the line of Type Product
        self.assertEqual(picking.invoice_state, "2binvoiced")
        self.picking_move_state(picking)
        invoice = create_with_form_inv_onshipping(self.env, picking)
        self.assertEqual(picking.invoice_state, "invoiced")
        self.assertEqual(invoice.move_type, "out_invoice")
        for line in invoice.invoice_line_ids:
            self.assertIn(line.sale_line_ids, so.order_line)
        # The analytic distribution of the Invoice Line comes from the
        # distribution model created in the common
        product_lines = invoice.invoice_line_ids.filtered(
            lambda ln: ln.product_id == self.product_storable_1
        )
        self.assertTrue(product_lines)
        for line in product_lines:
            self.assertTrue(line.analytic_distribution)
            self.assertIn(str(self.analytic_account.id), line.analytic_distribution)
        # The Brazilian case needs to generate the Fiscal Document
        self.assertTrue(
            invoice.fiscal_document_id,
            "Brazilian case should has Fiscal Document.",
        )

        # 2) Sale Order return (out_refund)
        # The return Fiscal Operation needs a Journal so the return Invoice
        # is created (it is a Sale/out_refund document)
        create_br_journal_and_set_fiscal_ops(
            self.env,
            so.company_id,
            so.fiscal_operation_id.return_fiscal_operation_id,
        )

        picking_devolution = self.run_picking_devolution(picking)
        invoice_devolution = create_with_form_inv_onshipping(
            self.env, picking_devolution
        )
        self.assertEqual(invoice_devolution.move_type, "out_refund")
        self.assertTrue(
            invoice_devolution.fiscal_document_id,
            "Brazilian Refund should has Fiscal Document.",
        )
        # The quantity returned by the return Wizard is not the same as the
        # original Invoice (the fixture has partial delivery/return), so what
        # is checked is that the return was invoiced with a value.
        self.assertGreater(
            invoice_devolution.amount_total,
            0.0,
            "Brazilian Refund Invoice should have a value.",
        )

    def test_02_compatible_with_international_case(self):
        """
        Test compatibility with international cases or
        without Fiscal Operation.
        """
        so_international = self.sale_order_1
        so_international.action_confirm()
        picking = so_international.picking_ids
        self.picking_move_state(picking)
        # International/Commercial case: without Fiscal Operation
        picking.fiscal_operation_id = False
        invoice = create_with_form_inv_onshipping(self.env, picking)
        invoice.action_post()
        self.assertFalse(
            invoice.fiscal_document_id,
            "International case should not has Fiscal Document.",
        )
        picking_devolution = create_with_form_return_picking(self.env, picking)
        invoice_devolution = create_with_form_inv_onshipping(
            self.env, picking_devolution
        )
        self.assertEqual(invoice_devolution.move_type, "out_refund")
        self.assertTrue(invoice_devolution.invoice_line_ids)
        self.assertGreater(invoice_devolution.amount_total, 0.0)
        self.assertFalse(
            invoice_devolution.fiscal_document_id,
            "International case should not has Fiscal Document.",
        )

    def test_03_synchronize_sale_partner_shipping_in_stock_picking(self):
        """
        Test that when partner_shipping_id is changed after the order is
        confirmed, the related stock.picking records get their partner_id
        updated (write override on sale.order).
        """
        so = self.sale_order_br_2
        so.action_confirm()
        picking = so.picking_ids
        self.assertTrue(picking, "No picking created for storable product")
        # Change shipping partner after confirmation
        so.partner_shipping_id = self.partner_stock_1_delivery_address
        self.assertEqual(so.partner_shipping_id, picking.partner_id)

    def test_04_grouped_sale_orders(self):
        """
        Test the grouping of Pickings from different Sale Orders (and one
        without Sale Order) in the same Invoice, joining the manual additional
        data of the Sale Orders (see _build_invoice_values_from_pickings).
        """
        so_1 = self.sale_order_br_1
        so_1.action_confirm()
        picking_1 = so_1.picking_ids
        self.picking_move_state(picking_1)

        so_2 = self.sale_order_br_2
        so_2.action_confirm()
        picking_2 = so_2.picking_ids
        self.picking_move_state(picking_2)

        so_3 = self.sale_order_br_3
        so_3.action_confirm()
        picking_3 = so_3.picking_ids
        self.picking_move_state(picking_3)

        picking_4 = self.picking_out_1
        # Moves without `sale_line_id` do not enter the Order fiscal dict:
        # `_get_new_picking_values` only uses the Order fiscal data when the
        # move has `sale_line_id`; without it the core values are kept.
        values = picking_4.move_ids._get_new_picking_values()
        self.assertFalse(values.get("fiscal_operation_id"))
        self.assertTrue(values, "Core values should be kept.")
        picking_4.set_to_be_invoiced()
        self.picking_move_state(picking_4)

        invoice = create_with_form_inv_onshipping(
            self.env, picking_1 | picking_2 | picking_3 | picking_4
        )
        # The two Orders with the same Partner/Picking Type are grouped in one
        # Invoice; the Picking with another Partner (Delivery Address) and the
        # one without Sale Order get their own Invoice
        self.assertEqual(len(invoice), 3)
        grouped = invoice.filtered(lambda inv: picking_1 in inv.picking_ids)
        self.assertEqual(len(grouped), 1)
        self.assertIn(picking_2, grouped.picking_ids)
        for picking in picking_3 | picking_4:
            split = invoice.filtered(lambda inv, p=picking: p in inv.picking_ids)
            self.assertEqual(len(split), 1, "Each Picking should have its Invoice.")
            self.assertNotIn(picking, grouped.picking_ids)
        # With more than one Sale Order the manual additional data is merged
        # (without duplicates) in the Invoice dictionary
        invoice_from_sale = invoice.filtered(
            lambda inv: inv.invoice_line_ids.sale_line_ids
        )
        self.assertTrue(invoice_from_sale, "No Invoice created from Sale Orders.")
        for inv in invoice_from_sale:
            self.assertEqual(
                inv.manual_customer_additional_data,
                "Manual Customer Additional Data",
            )
            self.assertEqual(
                inv.manual_fiscal_additional_data,
                "Manual Fiscal Additional Data",
            )

    def test_05_partner_invoice_id(self):
        """The Invoice created from the Picking uses the Order `partner_invoice_id`.
        Two cases: Order with an invoicing partner different from the Picking
        partner (Delivery Address) and Order with a Delivery Address informed
        in the `partner_invoice_id` -- in both the Invoice follows what is in
        the Sale Order.
        """
        # 1) Invoicing partner different from the Picking partner
        so = self.sale_order_br_4
        so.action_confirm()
        picking = so.picking_ids
        self.picking_move_state(picking)
        invoice = create_with_form_inv_onshipping(self.env, picking)
        # The Invoice partner is the Order partner_invoice_id, even when it
        # is different from the Picking partner (delivery address)
        self.assertEqual(invoice.partner_id, so.partner_invoice_id)

        # 2) `partner_invoice_id` is a delivery address
        so = self.sale_order_br_5
        so.action_confirm()
        picking = so.picking_ids
        self.picking_move_state(picking)
        invoice = create_with_form_inv_onshipping(self.env, picking)
        # Case where partner_invoice_id is a delivery address: the Invoice
        # follows what is in the Order
        self.assertEqual(invoice.partner_id, so.partner_invoice_id)

    def test_06_default_fiscal_operation_comes_from_sale_order(self):
        """The Picking default Fiscal Operation comes from the Sale Order.
        - Order without Fiscal Operation: keeps the super decision;
        - Order with a Fiscal Operation different from the super one: uses
          the Order one (see `_get_default_fiscal_operation`);
        - Order with the SAME Fiscal Operation as the super: keeps it.
        """
        # Order without Fiscal Operation (international/commercial case)
        so_international = self.sale_order_1
        so_international.action_confirm()
        picking = so_international.picking_ids
        picking.fiscal_operation_id = False
        self.assertFalse(so_international.fiscal_operation_id)
        self.assertFalse(picking._get_default_fiscal_operation())

        # Order with Fiscal Operation: the Order Fiscal Operation is used
        so = self.sale_order_br_2
        so.action_confirm()
        picking = so.picking_ids
        self.assertEqual(
            picking._get_default_fiscal_operation(), so.fiscal_operation_id
        )

        # When the super decision is already the Order Fiscal Operation
        picking.picking_type_id.fiscal_operation_id = so.fiscal_operation_id
        self.assertEqual(
            picking._get_default_fiscal_operation(), so.fiscal_operation_id
        )

    def test_07_move_keeps_operation_line_of_sale_line(self):
        """The delivery keeps the Fiscal Operation Line chosen in the Sale
        Order line and not the one the Partner/Product would give (see the
        stock.move `_compute_fiscal_operation_line_id`)."""
        # Reuses the fixture Order: each test runs in a `setUpClass` savepoint,
        # so it is back to "draft" at the beginning of this test. Creating an
        # Order only for this case costs ~0.40 s (measured).
        so = self.sale_order_br_1
        line = so.order_line.filtered("product_id")[:1]
        self.assertTrue(line, "One Product Line expected.")
        # Another Fiscal Operation Line, with a CFOP different from the one
        # mapped by the Partner/Product
        chosen = so.fiscal_operation_id.line_ids.filtered(
            lambda ln: (
                ln != line.fiscal_operation_line_id
                and ln.cfop_internal_id != line.cfop_id
            )
        )[:1]
        self.assertTrue(chosen, "No other Operation Line to choose.")
        line.fiscal_operation_line_id = chosen
        so.action_confirm()
        move = so.picking_ids.move_ids.filtered(lambda mv: mv.sale_line_id == line)
        self.assertEqual(len(move), 1, "One Move per Sale Line expected.")
        self.assertEqual(move.fiscal_operation_line_id, chosen)
        self.assertEqual(move.cfop_id, line.cfop_id)
