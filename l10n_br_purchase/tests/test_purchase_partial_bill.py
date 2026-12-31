# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged

TAX_FIELDS = (
    "icms_base",
    "icms_value",
    "ipi_base",
    "ipi_value",
    "pis_base",
    "pis_value",
    "cofins_base",
    "cofins_value",
    "amount_tax_included",
    "amount_tax_not_included",
    "amount_tax_withholding",
)


@tagged("post_install", "-at_install")
class TestPurchasePartialBill(TransactionCase):
    """A bill on part of the ordered quantity has the taxes of that quantity."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.env = cls.env(
            context=dict(cls.env.context, allowed_company_ids=cls.company.ids)
        )
        cls.product = cls.env.ref("product.product_product_12")
        cls.product.product_tmpl_id.purchase_method = "receive"
        operation = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.order = (
            cls.env["purchase.order"]
            .with_company(cls.company)
            .create(
                {
                    "partner_id": cls.env.ref("l10n_br_base.res_partner_akretion").id,
                    "company_id": cls.company.id,
                    "fiscal_operation_id": operation.id,
                    "order_line": [
                        Command.create(
                            {
                                "name": cls.product.name,
                                "product_id": cls.product.id,
                                "product_qty": 10.0,
                                "product_uom": cls.product.uom_id.id,
                                "price_unit": 100.0,
                                "date_planned": fields.Datetime.now(),
                                "fiscal_operation_id": operation.id,
                                "fiscal_operation_line_id": cls.env.ref(
                                    "l10n_br_fiscal.fo_compras_compras"
                                ).id,
                            }
                        )
                    ],
                }
            )
        )
        cls.order.order_line._onchange_fiscal_tax_ids()
        cls.order.button_confirm()

    def test_partial_receipt_bill_from_purchase_order(self):
        self.order.order_line.qty_received = 6.0
        self.order.action_create_invoice()
        bill = self.order.invoice_ids
        line = bill.invoice_line_ids.filtered(lambda ln: ln.display_type == "product")
        self.assertEqual(line.quantity, 6.0)

        fiscal_line = line.fiscal_document_line_id
        stored = {name: fiscal_line[name] for name in TAX_FIELDS}
        fiscal_line._compute_tax_fields()
        for name, value in stored.items():
            self.assertAlmostEqual(
                fiscal_line[name], value, 2, f"{name} is not the one of 6 units"
            )

        self.assertAlmostEqual(sum(bill.line_ids.mapped("balance")), 0.0, 2)
        payable = -sum(
            bill.line_ids.filtered(lambda ln: ln.display_type == "payment_term").mapped(
                "balance"
            )
        )
        self.assertAlmostEqual(payable, bill.amount_financial_total, 2)
        bill.invoice_date = fields.Date.today()
        bill.action_post()
        self.assertEqual(bill.state, "posted")
