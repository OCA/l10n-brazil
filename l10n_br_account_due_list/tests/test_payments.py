# Copyright (C) 2021 - TODAY Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import fields
from odoo.tests import Form, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install_l10n", "post_install", "-at_install")
class TestPayments(AccountTestInvoicingCommon):
    @classmethod
    # Pin the chart template on the core "generic_coa" (shipped by "account")
    # instead of letting it be guessed from the country: on Odoo 19 the US
    # guess resolves to the "l10n_us_account" module, which the OCA CI does
    # not install, and AccountTestInvoicingCommon then skips the whole
    # setUpClass with "Module required for the test is not installed".
    @AccountTestInvoicingCommon.setup_country("us")
    @AccountTestInvoicingCommon.setup_chart_template("generic_coa")
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))

    def _create_invoice(self, move_type, price_unit, tax, payment_term=None):
        """Create and post an invoice in the test company."""
        invoice_form = Form(
            self.env["account.move"].with_context(
                default_move_type=move_type,
            )
        )
        invoice_form.partner_id = self.partner_a
        invoice_form.ref = "Test l10n_br_account_due_list"
        if move_type == "in_invoice":
            invoice_form.invoice_date = fields.Date.today()
        if payment_term:
            invoice_form.invoice_payment_term_id = payment_term
        with invoice_form.invoice_line_ids.new() as line_form:
            line_form.name = "Line 1"
            line_form.price_unit = price_unit
            line_form.quantity = 1
            line_form.tax_ids.clear()
            line_form.tax_ids.add(tax)
        invoice = invoice_form.save()
        invoice.action_post()
        return invoice

    def _register_payment(self, invoices):
        """Register a single payment for the given invoices."""
        ctx = {
            "active_ids": invoices.ids,
            "active_id": invoices[0].id,
            "active_model": "account.move",
        }
        payment = Form(self.env["account.payment.register"].with_context(**ctx))
        payment_register = payment.save()
        payment_register.action_create_payments()

    def test_01_receivable(self):
        invoice = self._create_invoice("out_invoice", 200.0, self.tax_sale_a)

        expected_amount = invoice.amount_total
        self.assertEqual(len(invoice.due_line_ids), 1)
        self.assertEqual(invoice.due_line_ids[0].debit, expected_amount)
        self.assertEqual(
            invoice.due_line_ids[0].account_id,
            self.company_data["default_account_receivable"],
        )
        self.assertEqual(len(invoice.payment_move_line_ids), 0)

        # register payment
        self._register_payment(invoice)

        self.assertEqual(len(invoice.payment_move_line_ids), 1)
        self.assertEqual(invoice.payment_move_line_ids[0].credit, expected_amount)
        self.assertEqual(
            invoice.payment_move_line_ids[0].account_id,
            self.company_data["default_account_receivable"],
        )

    def test_02_payable(self):
        invoice = self._create_invoice("in_invoice", 100.0, self.tax_purchase_a)

        expected_amount = invoice.amount_total
        self.assertEqual(len(invoice.due_line_ids), 1)
        self.assertEqual(invoice.due_line_ids[0].credit, expected_amount)
        self.assertEqual(
            invoice.due_line_ids[0].account_id,
            self.company_data["default_account_payable"],
        )
        self.assertEqual(len(invoice.payment_move_line_ids), 0)

        # register payment
        self._register_payment(invoice)

        self.assertEqual(len(invoice.payment_move_line_ids), 1)
        self.assertEqual(invoice.payment_move_line_ids[0].debit, expected_amount)
        self.assertEqual(
            invoice.payment_move_line_ids[0].account_id,
            self.company_data["default_account_payable"],
        )

    def test_03_installments(self):
        """A payment term builds one due line per installment."""
        invoice = self._create_invoice(
            "out_invoice", 1000.0, self.tax_sale_a, payment_term=self.pay_terms_b
        )

        self.assertEqual(len(invoice.due_line_ids), 2)
        self.assertEqual(
            set(invoice.due_line_ids.mapped("display_type")), {"payment_term"}
        )
        self.assertAlmostEqual(
            sum(invoice.due_line_ids.mapped("debit")), invoice.amount_total, 2
        )
        self.assertEqual(
            invoice.due_line_ids.account_id,
            self.company_data["default_account_receivable"],
        )

    def test_04_several_invoices(self):
        """The payment lines compute works on a multi record recordset."""
        invoices = self._create_invoice(
            "out_invoice", 200.0, self.tax_sale_a
        ) | self._create_invoice("out_invoice", 300.0, self.tax_sale_a)

        self._register_payment(invoices)

        # reading the field on the recordset computes both invoices at once
        self.assertEqual(len(invoices.mapped("payment_move_line_ids")), 2)
        for invoice in invoices:
            self.assertEqual(len(invoice.payment_move_line_ids), 1)
            self.assertEqual(invoice.payment_move_line_ids.credit, invoice.amount_total)
            self.assertEqual(
                invoice.payment_move_line_ids.account_id,
                self.company_data["default_account_receivable"],
            )
