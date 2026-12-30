# Copyright 2026 - TODAY, Wesley Oliveira <wesley.oliveira@escodoo.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase
from odoo.tests.common import tagged


@tagged("post_install", "-at_install")
class TestSaleOrderAmount(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente1_sp")
        # FURN_8855 has IPI, a tax not included in the price
        cls.product = cls.env.ref("product.product_product_27")
        cls.fiscal_operation = cls.env.ref("l10n_br_fiscal.fo_venda")

    def test_amounts_of_order_created_on_server(self):
        """The order amounts take the taxes into account when the lines are
        created without the form view, as the blanket order wizard does"""
        operation_line = self.fiscal_operation.line_definition(
            self.company, self.partner, self.product
        )
        order = self.env["sale.order"].create(
            {
                "company_id": self.company.id,
                "partner_id": self.partner.id,
                "fiscal_operation_id": self.fiscal_operation.id,
                "order_line": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "product_uom_qty": 2.0,
                            "price_unit": 100.0,
                            "fiscal_operation_id": self.fiscal_operation.id,
                            "fiscal_operation_line_id": operation_line.id,
                        },
                    )
                ],
            }
        )
        line = order.order_line
        self.assertTrue(line.fiscal_amount_tax)
        self.assertEqual(line.price_tax, line.fiscal_amount_tax)
        self.assertEqual(line.price_total, line.fiscal_amount_total)
        self.assertEqual(order.amount_tax, line.fiscal_amount_tax)
        self.assertEqual(
            order.amount_total, order.amount_untaxed + line.fiscal_amount_tax
        )

    def test_amounts_when_fiscal_amounts_are_read_first(self):
        """The line amounts follow the fiscal ones when these are read while
        the line is still to be recomputed, as the procurement does"""
        order = self.env["sale.order"].create(
            {
                "company_id": self.company.id,
                "partner_id": self.partner.id,
                "fiscal_operation_id": self.fiscal_operation.id,
            }
        )
        line = self.env["sale.order.line"].create(
            {
                "order_id": order.id,
                "product_id": self.product.id,
                "price_unit": 100.0,
                "fiscal_operation_id": self.fiscal_operation.id,
                "fiscal_operation_line_id": self.fiscal_operation.line_definition(
                    self.company, self.partner, self.product
                ).id,
            }
        )
        order.force_compute_delivery_costs_by_total = True
        order.amount_freight_value = 10.0
        line._prepare_br_fiscal_dict()
        self.assertEqual(line.fiscal_amount_untaxed, 110.0)
        self.assertEqual(line.price_subtotal, 110.0)
        self.assertEqual(order.amount_untaxed, 110.0)

    def test_invoice_with_the_tax_that_replaced_the_one_of_the_order(self):
        """An order confirmed before the change of a rate and invoiced after it"""
        old_tax = self.env.ref("l10n_br_fiscal.tax_cbs_0_9")
        old_tax.replaced_on = "2099-01-01"
        old_ibs = self.env.ref("l10n_br_fiscal.tax_ibs_0_1")
        new_ibs = old_ibs.copy({"name": "IBS 9%", "percent_amount": 9})
        order = self.env["sale.order"].create(
            {
                "company_id": self.company.id,
                "partner_id": self.partner.id,
                "fiscal_operation_id": self.fiscal_operation.id,
                "order_line": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "product_uom_qty": 2.0,
                            "price_unit": 100.0,
                            "fiscal_operation_id": self.fiscal_operation.id,
                        },
                    )
                ],
            }
        )
        line = order.order_line
        line.cbs_tax_id = old_tax
        line.ibs_tax_id = old_ibs
        order.action_confirm()
        line.qty_delivered = 2.0
        cbs_base = line.cbs_base
        self.assertAlmostEqual(line.cbs_value, cbs_base * 0.009, 2)
        old_tax.replaced_on = "2020-01-01"
        old_ibs.write({"replaced_by_id": new_ibs.id, "replaced_on": "2020-01-01"})
        invoice_line = order._create_invoices().invoice_line_ids
        self.assertEqual(invoice_line.cbs_tax_id, old_tax.replaced_by_id)
        self.assertEqual(invoice_line.ibs_tax_id, new_ibs)
        self.assertLessEqual(
            old_tax.replaced_by_id | new_ibs, invoice_line.fiscal_tax_ids
        )
        self.assertAlmostEqual(invoice_line.cbs_base, cbs_base, 2)
        self.assertAlmostEqual(invoice_line.cbs_value, cbs_base * 0.104, 2)
        self.assertEqual(invoice_line.icms_value, line.icms_value)
        self.assertEqual(invoice_line.price_total, line.price_total)
        # the order keeps what was agreed
        self.assertEqual(line.cbs_tax_id, old_tax)
