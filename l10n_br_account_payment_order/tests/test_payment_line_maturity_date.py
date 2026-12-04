# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import timedelta

from odoo import Command, fields
from odoo.tests.common import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestPaymentLineMaturityDate(AccountTestInvoicingCommon):
    """ml_maturity_date must be stored for every payment line, not only for
    invoices with a CNAB payment mode, otherwise draft2open falls back to today.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.chart_template = "generic_coa"
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.company_data["company"]
        if hasattr(cls.company, "_localization_use_documents"):
            cls.env["account.journal"].search([]).l10n_latam_use_documents = False
        cls.env.user.company_id = cls.company.id
        cls.cnab_method = cls.env.ref(
            "l10n_br_account_payment_order.payment_mode_type_cnab240_out"
        )
        cls.payment_mode = cls.env["account.payment.mode"].create(
            {
                "bank_account_link": "variable",
                "name": "CNAB Transfer",
                "company_id": cls.company.id,
                "payment_method_id": cls.cnab_method.id,
                "payment_mode_domain": "ted",
                "payment_order_ok": True,
                "variable_journal_ids": cls.company_data["default_journal_bank"],
            }
        )
        cls.due_date = fields.Date.today() + timedelta(days=15)

    def _create_order(self):
        return self.env["account.payment.order"].create(
            {
                "payment_mode_id": self.payment_mode.id,
                "payment_type": "outbound",
                "date_prefered": "due",
                "journal_id": self.company_data["default_journal_bank"].id,
            }
        )

    def test_journal_entry_line_keeps_maturity_date(self):
        """Journal entry lines have no payment mode but keep the due date."""
        entry = self.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": self.company_data["default_journal_misc"].id,
                "date": fields.Date.today(),
                "line_ids": [
                    Command.create(
                        {
                            "account_id": self.company_data[
                                "default_account_expense"
                            ].id,
                            "debit": 100.0,
                        }
                    ),
                    Command.create(
                        {
                            "account_id": self.company_data[
                                "default_account_payable"
                            ].id,
                            "partner_id": self.partner_a.id,
                            "credit": 100.0,
                            "date_maturity": self.due_date,
                        }
                    ),
                ],
            }
        )
        entry.action_post()
        aml = entry.line_ids.filtered(
            lambda line: line.account_id.account_type == "liability_payable"
        )
        self.assertFalse(aml.payment_mode_id)
        order = self._create_order()
        payline = aml.create_payment_line_from_move_line(order)
        payline.order_id = order
        self.assertEqual(payline.ml_maturity_date, self.due_date)
        self.assertEqual(payline.move_id, entry)
        order.draft2open()
        self.assertEqual(payline.date, self.due_date)

    def test_invoice_line_keeps_maturity_date(self):
        """Regression: invoice lines with a CNAB mode keep the due date."""
        invoice = self.env["account.move"].create(
            {
                "partner_id": self.partner_a.id,
                "move_type": "in_invoice",
                "ref": "Test Bill Maturity",
                "invoice_date": fields.Date.today(),
                "company_id": self.company.id,
                "payment_mode_id": self.payment_mode.id,
                "journal_id": self.company_data["default_journal_purchase"].id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product_a.id,
                            "quantity": 1.0,
                            "price_unit": 300.0,
                        }
                    )
                ],
            }
        )
        invoice.action_post()
        aml = invoice.line_ids.filtered(
            lambda line: line.account_id.account_type == "liability_payable"
        )
        aml.date_maturity = self.due_date
        order = self._create_order()
        payline = aml.create_payment_line_from_move_line(order)
        payline.order_id = order
        self.assertEqual(payline.ml_maturity_date, self.due_date)
        self.assertEqual(payline.move_id, invoice)
        order.draft2open()
        self.assertEqual(payline.date, self.due_date)
