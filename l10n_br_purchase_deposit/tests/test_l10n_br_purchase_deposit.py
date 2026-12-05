# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestL10nBrPurchaseDeposit(TransactionCase):
    """A vendor deposit is billed without fiscal document and deducted from
    the final bills, which keep the full value of the goods in the fiscal
    document of the vendor."""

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
        cls.advance_account = cls.env["account.account"].create(
            {
                "code": "1.1.9.9.99",
                "name": "Vendor deposits",
                "account_type": "asset_prepayments",
                "reconcile": True,
                "company_ids": [Command.set(cls.company.ids)],
            }
        )
        cls.deposit_product = (
            cls.env["product.product"]
            .with_company(cls.company)
            .create(
                {
                    "name": "Vendor deposit",
                    "type": "service",
                    "purchase_method": "purchase",
                    "company_id": False,
                    "supplier_taxes_id": [Command.clear()],
                    "property_account_expense_id": cls.advance_account.id,
                }
            )
        )
        cls.company.purchase_deposit_product_id = cls.deposit_product
        cls.product = cls.env.ref("product.product_product_12")
        cls.product.product_tmpl_id.purchase_method = "receive"
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.fiscal_operation = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.fiscal_operation_line = cls.env.ref("l10n_br_fiscal.fo_compras_compras")
        cls.bank_journal = cls.env["account.journal"].search(
            [("company_id", "=", cls.company.id), ("type", "=", "bank")], limit=1
        ) or cls.env["account.journal"].create(
            {
                "name": "Bank",
                "code": "BNKDP",
                "type": "bank",
                "company_id": cls.company.id,
            }
        )

    # helpers

    def _create_order(
        self, qty=10.0, price=100.0, operation_line=None, partner=None, currency=None
    ):
        currency_vals = {"currency_id": currency.id} if currency else {}
        order = (
            self.env["purchase.order"]
            .with_company(self.company)
            .create(
                {
                    **currency_vals,
                    "partner_id": (partner or self.partner).id,
                    "company_id": self.company.id,
                    "fiscal_operation_id": self.fiscal_operation.id,
                    "order_line": [
                        Command.create(
                            {
                                "name": self.product.name,
                                "product_id": self.product.id,
                                "product_qty": qty,
                                "product_uom": self.product.uom_id.id,
                                "price_unit": price,
                                "date_planned": fields.Datetime.now(),
                                "fiscal_operation_id": self.fiscal_operation.id,
                                "fiscal_operation_line_id": (
                                    operation_line or self.fiscal_operation_line
                                ).id,
                            }
                        )
                    ],
                }
            )
        )
        order.order_line._onchange_fiscal_tax_ids()
        order.button_confirm()
        return order

    def _register_deposit(self, order, amount, method="fixed"):
        before = order.invoice_ids
        ctx = {
            "active_id": order.id,
            "active_ids": order.ids,
            "active_model": "purchase.order",
        }
        wizard_form = Form(self.env["purchase.advance.payment.inv"].with_context(**ctx))
        wizard_form.advance_payment_method = method
        wizard_form.amount = amount
        wizard_form.save().create_invoices()
        return order.invoice_ids - before

    def _goods_line(self, order):
        return order.order_line.filtered(lambda ln: not ln.is_deposit)

    def _receive(self, order, qty):
        self._goods_line(order).qty_received = qty

    def _final_bill(self, order):
        before = order.invoice_ids
        order.action_create_invoice()
        bill = order.invoice_ids - before
        self.assertEqual(len(bill), 1)
        bill.invoice_date = fields.Date.today()
        return bill

    def _pay(self, bill):
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=bill.ids
        ).create({"journal_id": self.bank_journal.id})._create_payments()

    def _advance_balance(self, moves):
        return sum(
            moves.line_ids.filtered(
                lambda ln: ln.account_id == self.advance_account
            ).mapped("balance")
        )

    def _payable(self, bill):
        return -sum(
            bill.line_ids.filtered(lambda ln: ln.display_type == "payment_term").mapped(
                "balance"
            )
        )

    def _deduction_lines(self, bill):
        return bill.invoice_line_ids.filtered(lambda ln: ln.purchase_line_id.is_deposit)

    # tests

    def test_deposit_line_and_bill_without_fiscal_document(self):
        order = self._create_order()
        deposit_bill = self._register_deposit(order, 1000.0)

        deposit_line = order.order_line.filtered("is_deposit")
        self.assertTrue(deposit_line)
        self.assertFalse(deposit_line.fiscal_operation_id)
        self.assertFalse(deposit_line.fiscal_operation_line_id)
        self.assertFalse(deposit_line.fiscal_tax_ids)
        self.assertFalse(deposit_line.taxes_id)
        # the deposit line does not change the amounts of the order
        self.assertAlmostEqual(
            order.amount_total, self._goods_line(order).fiscal_amount_total, 2
        )

        self.assertEqual(deposit_bill.move_type, "in_invoice")
        self.assertFalse(deposit_bill.fiscal_operation_id)
        self.assertFalse(deposit_bill.fiscal_document_id)
        self.assertEqual(deposit_bill.amount_total, 1000.0)
        self.assertFalse(deposit_bill.invoice_line_ids.tax_ids)
        self.assertEqual(self._advance_balance(deposit_bill), 1000.0)
        self.assertEqual(self._payable(deposit_bill), 1000.0)

    def test_full_deposit_paid_then_final_bill(self):
        order = self._create_order()
        deposit_bill = self._register_deposit(order, 1000.0)
        deposit_bill.invoice_date = fields.Date.today()
        deposit_bill.action_post()
        self._pay(deposit_bill)
        self.assertIn(deposit_bill.payment_state, ("paid", "in_payment"))
        self.assertEqual(order.order_line.filtered("is_deposit").qty_invoiced, 1.0)

        self._receive(order, 10.0)
        bill = self._final_bill(order)

        document = bill.fiscal_document_id
        goods = self._goods_line(order)
        self.assertTrue(document)
        self.assertEqual(len(document.fiscal_line_ids), 1)
        # the fiscal document keeps the full value of the goods
        self.assertAlmostEqual(
            document.fiscal_amount_total, goods.fiscal_amount_total, 2
        )
        deduction = self._deduction_lines(bill)
        self.assertEqual(len(deduction), 1)
        self.assertFalse(deduction.fiscal_document_line_id)
        self.assertEqual(deduction.account_id, self.advance_account)
        self.assertAlmostEqual(deduction.balance, -1000.0, 2)
        financial = bill.amount_financial_total
        self.assertAlmostEqual(self._payable(bill), financial - 1000.0, 2)

        bill.action_post()
        self.assertEqual(bill.state, "posted")
        self.assertEqual(bill.move_type, "in_invoice")
        self.assertAlmostEqual(self._advance_balance(deposit_bill | bill), 0.0, 2)
        self.assertAlmostEqual(bill.amount_residual, financial - 1000.0, 2)
        deposit_line = order.order_line.filtered("is_deposit")
        self.assertEqual(deposit_line.qty_invoiced, 0.0)
        self.assertEqual(deposit_line.qty_to_invoice, 0.0)
        # posting the final bill keeps the deposit of the order
        self.assertEqual(deposit_line.price_unit, 1000.0)

    def test_partial_deposit(self):
        order = self._create_order()
        deposit_bill = self._register_deposit(order, 400.0)
        deposit_bill.invoice_date = fields.Date.today()
        deposit_bill.action_post()
        self._receive(order, 10.0)
        bill = self._final_bill(order)
        financial = bill.amount_financial_total
        self.assertAlmostEqual(self._payable(bill), financial - 400.0, 2)
        bill.action_post()
        self.assertAlmostEqual(bill.amount_residual, financial - 400.0, 2)
        self.assertAlmostEqual(self._advance_balance(deposit_bill | bill), 0.0, 2)

    def test_partial_receipt_caps_the_deduction(self):
        """6 of 10 received with a deposit worth the whole order: the first bill
        deducts only its own amount and the rest goes to the second bill."""
        order = self._create_order()
        deposit_bill = self._register_deposit(order, 1000.0)
        deposit_bill.invoice_date = fields.Date.today()
        deposit_bill.action_post()

        self._receive(order, 6.0)
        first = self._final_bill(order)
        first_financial = first.amount_financial_total
        self.assertLess(first_financial, 1000.0)
        self.assertEqual(first.move_type, "in_invoice")
        self.assertAlmostEqual(
            self._deduction_lines(first).balance, -first_financial, 2
        )
        self.assertAlmostEqual(self._payable(first), 0.0, 2)
        first.action_post()
        self.assertAlmostEqual(first.amount_residual, 0.0, 2)
        deposit_line = order.order_line.filtered("is_deposit")
        self.assertEqual(deposit_line.qty_to_invoice, -1.0)

        self._receive(order, 10.0)
        second = self._final_bill(order)
        left = 1000.0 - first_financial
        self.assertAlmostEqual(self._deduction_lines(second).balance, -left, 2)
        second_financial = second.amount_financial_total
        second.action_post()
        self.assertAlmostEqual(second.amount_residual, second_financial - left, 2)
        self.assertAlmostEqual(
            self._advance_balance(deposit_bill | first | second), 0.0, 2
        )
        self.assertEqual(deposit_line.qty_to_invoice, 0.0)

    def test_several_deposits(self):
        order = self._create_order()
        deposits = self._register_deposit(order, 300.0)
        deposits |= self._register_deposit(order, 200.0)
        self.assertEqual(len(deposits), 2)
        deposits.invoice_date = fields.Date.today()
        deposits.action_post()
        self._receive(order, 10.0)
        bill = self._final_bill(order)
        self.assertEqual(len(self._deduction_lines(bill)), 2)
        financial = bill.amount_financial_total
        bill.action_post()
        self.assertAlmostEqual(bill.amount_residual, financial - 500.0, 2)
        self.assertAlmostEqual(self._advance_balance(deposits | bill), 0.0, 2)

    def test_percentage_deposit(self):
        order = self._create_order()
        deposit_bill = self._register_deposit(order, 50.0, method="percentage")
        self.assertAlmostEqual(deposit_bill.amount_total, order.amount_untaxed / 2, 2)

    def test_bill_without_deposit_is_unchanged(self):
        order = self._create_order()
        self._receive(order, 10.0)
        bill = self._final_bill(order)
        self.assertFalse(self._deduction_lines(bill))
        self.assertFalse(
            bill.invoice_line_ids.filtered(lambda ln: ln._is_financial_only_line())
        )
        self.assertAlmostEqual(self._payable(bill), bill.amount_financial_total, 2)
        self.assertAlmostEqual(
            bill.amount_total, bill.fiscal_document_id.fiscal_amount_total, 2
        )

    def test_receipt_without_payable_does_not_deduct(self):
        """A receipt with no payable (bonus, 1.910) keeps the whole deposit for
        the next bill of the order."""
        bonus_line = self.fiscal_operation_line.copy(
            {
                "name": "Bonus receipt",
                "cfop_internal_id": self.env.ref("l10n_br_fiscal.cfop_1910").id,
                "cfop_external_id": self.env.ref("l10n_br_fiscal.cfop_2910").id,
            }
        )
        order = self._create_order(operation_line=bonus_line)
        deposit_bill = self._register_deposit(order, 300.0)
        deposit_bill.invoice_date = fields.Date.today()
        deposit_bill.action_post()
        self._receive(order, 10.0)
        bill = self._final_bill(order)

        self.assertFalse(bill.invoice_line_ids.cfop_id.finance_move)
        self.assertFalse(self._deduction_lines(bill))
        self.assertAlmostEqual(self._payable(bill), 0.0, 2)
        deposit_line = order.order_line.filtered("is_deposit")
        self.assertAlmostEqual(deposit_line._get_deposit_remaining_amount(), 300.0, 2)
        self.assertEqual(deposit_line.qty_to_invoice, -1.0)

    def test_foreign_vendor_deposit_in_the_order_currency(self):
        """A deposit to a vendor abroad is paid before the import document
        exists: it is billed without fiscal document and deducted from the
        final bill in the currency of the order."""
        usd = self.env.ref("base.USD")
        usd.active = True
        self.env["res.currency.rate"].create(
            {
                "name": fields.Date.today(),
                "rate": 0.2,
                "currency_id": usd.id,
                "company_id": self.company.id,
            }
        )
        vendor = self.env.ref("l10n_br_base.res_partner_exterior")
        order = self._create_order(price=100.0, partner=vendor, currency=usd)
        # an import CFOP (3.xxx), from the cfop_export_id of the operation line
        self.assertEqual(self._goods_line(order).cfop_id.code[:1], "3")

        deposit_bill = self._register_deposit(order, 400.0)
        self.assertEqual(deposit_bill.currency_id, usd)
        self.assertFalse(deposit_bill.fiscal_document_id)
        deposit_bill.invoice_date = fields.Date.today()
        deposit_bill.action_post()
        self.assertAlmostEqual(deposit_bill.amount_total, 400.0, 2)
        # 400.00 USD at 5.00 BRL
        self.assertAlmostEqual(self._advance_balance(deposit_bill), 2000.0, 2)

        self._receive(order, 10.0)
        bill = self._final_bill(order)
        self.assertEqual(bill.currency_id, usd)
        deduction = self._deduction_lines(bill)
        self.assertEqual(len(deduction), 1)
        self.assertFalse(deduction.fiscal_document_line_id)
        self.assertAlmostEqual(deduction.amount_currency, -400.0, 2)
        financial = bill.amount_financial_total
        bill.action_post()
        self.assertEqual(bill.move_type, "in_invoice")
        self.assertAlmostEqual(bill.amount_residual, financial - 400.0, 2)
        self.assertAlmostEqual(self._advance_balance(deposit_bill | bill), 0.0, 2)

    def test_nothing_received_is_not_billed(self):
        """A deposit alone does not make a bill: with nothing received, the
        order has nothing to bill and the deposit stays to deduct."""
        order = self._create_order()
        deposit_bill = self._register_deposit(order, 400.0)
        deposit_bill.invoice_date = fields.Date.today()
        deposit_bill.action_post()
        self.assertEqual(order.invoice_status, "no")
        before = order.invoice_ids
        with self.assertRaises(UserError):
            order.action_create_invoice()
        self.assertEqual(order.invoice_ids, before)
        deposit_line = order.order_line.filtered("is_deposit")
        self.assertAlmostEqual(deposit_line._get_deposit_remaining_amount(), 400.0, 2)

    def test_deposit_product_without_account_is_refused(self):
        """Without its own account, the deposit would be posted to the expense
        account of the product category (cost of goods)."""
        self.deposit_product.with_company(
            self.company
        ).property_account_expense_id = False
        order = self._create_order()
        with self.assertRaises(UserError):
            self._register_deposit(order, 400.0)

    def test_deposit_line_with_fiscal_operation_from_before(self):
        """A deposit line made before this module was installed has the
        default fiscal operation of the order and its taxes. The final bill
        deducts it outside the fiscal document: the entry has the taxes of the
        goods only, and nothing is left to pay for a full deposit."""
        company = self.env.ref("l10n_br_base.empresa_lucro_real")
        self.env.user.company_ids |= company
        self.env.user.company_id = company
        self.env = self.env(
            context=dict(self.env.context, allowed_company_ids=company.ids)
        )
        self.company = company
        self.advance_account = self.env["account.account"].create(
            {
                "code": "1.1.9.9.98",
                "name": "Vendor deposits",
                "account_type": "asset_prepayments",
                "reconcile": True,
                "company_ids": [Command.set(company.ids)],
            }
        )
        self.deposit_product.with_company(
            company
        ).property_account_expense_id = self.advance_account
        company.purchase_deposit_product_id = self.deposit_product

        order = self._create_order(qty=1.0, price=800.0)
        goods = self._goods_line(order)
        deposit_bill = self._register_deposit(order, goods.fiscal_amount_total)
        deposit_bill.invoice_date = fields.Date.today()
        deposit_bill.action_post()
        deposit_line = order.order_line.filtered("is_deposit")
        deposit_line.write(
            {
                "fiscal_operation_id": self.fiscal_operation.id,
                "fiscal_operation_line_id": self.fiscal_operation_line.id,
            }
        )
        deposit_line._onchange_fiscal_tax_ids()
        self.assertTrue(deposit_line.fiscal_tax_ids)

        self._receive(order, 1.0)
        bill = self._final_bill(order)
        deduction = self._deduction_lines(bill)
        self.assertEqual(len(deduction), 1)
        self.assertFalse(deduction.fiscal_document_line_id)
        self.assertFalse(deduction.tax_ids)
        self.assertFalse(deposit_line.fiscal_operation_id)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 1)
        document_line = bill.fiscal_document_id.fiscal_line_ids
        taxes = document_line.icms_value + document_line.pis_value
        taxes += document_line.cofins_value + document_line.ipi_value
        self.assertTrue(taxes)
        tax_lines = bill.line_ids.filtered("tax_line_id")
        self.assertAlmostEqual(
            sum(tax_lines.filtered(lambda ln: ln.balance > 0).mapped("balance")),
            taxes,
            2,
        )
        bill.action_post()
        self.assertEqual(bill.move_type, "in_invoice")
        self.assertAlmostEqual(
            self._payable(bill),
            bill.amount_financial_total - goods.fiscal_amount_total,
            2,
        )
        self.assertAlmostEqual(self._advance_balance(deposit_bill | bill), 0.0, 2)
