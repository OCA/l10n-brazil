from unittest.mock import patch

from odoo.exceptions import UserError, ValidationError
from odoo.tests.common import TransactionCase, tagged

GENERATE = (
    "odoo.addons.l10n_br_payment.models.account_move.AccountMove.generate_boletos"
)
ISSUES = (
    "odoo.addons.l10n_br_payment.models.payment_provider.PaymentProvider"
    "._boleto_issues_charges"
)
ISSUE = (
    "odoo.addons.l10n_br_payment.models.payment_transaction.PaymentTransaction"
    ".generate_boleto"
)


@tagged("post_install", "-at_install")
class TestL10nBrPaymentBoleto(TransactionCase):
    def setUp(self):
        super().setUp()
        self.payment_provider = self.env["payment.provider"].create(
            {"name": "Test Payment Provider", "code": "none", "state": "enabled"}
        )
        journal = self.env["account.journal"].search(
            [
                ("type", "in", ("bank", "cash")),
                ("company_id", "=", self.env.company.id),
            ],
            limit=1,
        )
        self.payment_mode = self.env["account.payment.mode"].create(
            {
                "name": "Test Payment Mode",
                "bank_account_link": "fixed",
                "fixed_journal_id": journal.id,
                "generate_boletos_on_invoice": True,
                "payment_provider_id": self.payment_provider.id,
                "payment_method_id": self.env.ref(
                    "account.account_payment_method_manual_in"
                ).id,
            }
        )
        self.account_move = self._create_move("out_invoice", self.payment_mode)

    def _create_move(self, move_type, payment_mode):
        return self.env["account.move"].create(
            {
                "move_type": move_type,
                "partner_id": self.env.ref("base.res_partner_1").id,
                "invoice_date": "2023-01-01",
                "invoice_line_ids": [
                    (0, 0, {"name": "Test Product", "quantity": 1, "price_unit": 100})
                ],
                "payment_mode_id": payment_mode.id,
            }
        )

    def test_generate_boletos_refused_on_a_cnab_mode(self):
        if "payment_order_ok" not in self.payment_mode._fields:
            self.skipTest("account_payment_order is not installed")
        Method = self.env["account.payment.method"]
        cnab = Method.search(
            [("code", "=", "240"), ("payment_type", "=", "inbound")], limit=1
        ) or Method.create(
            {"name": "CNAB 240", "code": "240", "payment_type": "inbound"}
        )
        with self.assertRaisesRegex(ValidationError, "payment orders"):
            self.env["account.payment.mode"].create(
                {
                    "name": "CNAB with boletos",
                    "bank_account_link": "variable",
                    "payment_method_id": cnab.id,
                    "payment_order_ok": True,
                    # CNAB refuses grouped lines (l10n_br_account_payment_order).
                    "group_lines": False,
                    "generate_boletos_on_invoice": True,
                    "payment_provider_id": self.payment_provider.id,
                }
            )

    def test_generate_boletos_on_invoice_flag(self):
        with patch(GENERATE) as generate:
            self.account_move.action_post()
            generate.assert_called_once()
        self.payment_mode.generate_boletos_on_invoice = False
        with patch(GENERATE) as generate:
            self.account_move.copy().action_post()
            generate.assert_not_called()

    def test_generate_boletos_of_several_invoices(self):
        moves = self.account_move | self.account_move.copy()
        with patch(GENERATE) as generate:
            moves.action_post()
            self.assertEqual(generate.call_count, 2)

    def test_generate_boletos_without_provider(self):
        self.payment_mode.payment_provider_id = False
        with self.assertRaises(UserError):
            self.account_move.action_post()

    def test_generate_boletos_on_autopost(self):
        self.account_move.write({"auto_post": "at_date", "checked": True})
        with patch(GENERATE) as generate:
            self.env["account.move"]._autopost_draft_entries()
            generate.assert_called()
        self.assertEqual(self.account_move.state, "posted")

    def test_only_customer_invoices_in_an_inbound_mode(self):
        # Without a provider, a charge attempt raises.
        self.payment_mode.payment_provider_id = False
        refund = self._create_move("out_refund", self.payment_mode)
        refund.action_post()
        self.assertFalse(refund.generate_boletos())
        outbound_mode = self.payment_mode.copy(
            {
                "payment_method_id": self.env.ref(
                    "account.account_payment_method_manual_out"
                ).id
            }
        )
        bill = self._create_move("in_invoice", outbound_mode)
        bill.action_post()
        self.assertFalse(bill.generate_boletos())

    def _two_installments(self):
        self.account_move.invoice_payment_term_id = self.env[
            "account.payment.term"
        ].create(
            {
                "name": "Two installments",
                "line_ids": [
                    (0, 0, {"value": "percent", "value_amount": 50, "nb_days": 0}),
                    (0, 0, {"value": "percent", "value_amount": 50, "nb_days": 30}),
                ],
            }
        )

    def _charges(self, move):
        return move.transaction_ids.filtered("is_boleto_payment")

    def test_one_charge_per_open_installment(self):
        self._two_installments()
        with patch(ISSUES, return_value=True), patch(ISSUE) as issue:
            self.account_move.action_post()
            self.assertEqual(issue.call_count, 2)
            charges = self._charges(self.account_move)
            self.assertEqual(charges.move_line_id, self.account_move.due_line_ids)
            self.assertEqual(sorted(charges.mapped("amount")), [50.0, 50.0])
            # Installments with a live charge get no other one.
            self.assertFalse(self.account_move.generate_boletos())
            self.assertEqual(issue.call_count, 2)

    def test_provider_that_issues_no_charge(self):
        self.account_move.action_post()
        self.assertFalse(self._charges(self.account_move))

    def test_disabled_provider(self):
        self.payment_provider.state = "disabled"
        with patch(ISSUES, return_value=True), self.assertRaises(UserError):
            self.account_move.action_post()

    def test_foreign_currency_charged_in_the_company_currency(self):
        company_currency = self.account_move.company_id.currency_id
        other = self.env.ref("base.EUR")
        if other == company_currency:
            other = self.env.ref("base.USD")
        other.active = True
        self.env["res.currency.rate"].create(
            {"currency_id": other.id, "name": "2023-01-01", "rate": 0.2}
        )
        self.account_move.currency_id = other
        with patch(ISSUES, return_value=True), patch(ISSUE):
            self.account_move.action_post()
        charge = self._charges(self.account_move)
        self.assertEqual(charge.currency_id, company_currency)
        self.assertAlmostEqual(charge.amount, 500.0)
