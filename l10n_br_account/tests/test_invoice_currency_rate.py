# Copyright 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo.tests import Form, tagged

from .common import AccountMoveBRCommon


@tagged("post_install", "-at_install")
class TestInvoiceCurrencyRate(AccountMoveBRCommon):
    """Changing the currency rate of a draft invoice keeps its taxes.

    The rate can be typed on the invoice or refreshed to the invoice date.
    Each change must only convert the amounts again: the taxes in the invoice
    currency stay the same and the receivable is the total at the new rate.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["account.chart.template"].load_fiscal_taxes(
            companies=[cls.company_data["company"]]
        )
        cls.configure_normal_company_taxes()
        # The taxes also get their deductible counterpart lines, the case where
        # more than one tax line shares the same base.
        cls.env.ref("l10n_br_fiscal.fo_venda").deductible_taxes = True
        cls.usd = cls.setup_other_currency("USD", rates=[("2019-01-01", 0.2)])

    def _invoice(self):
        return self.init_invoice(
            "out_invoice",
            products=[self.product_a],
            currency=self.usd,
            document_type=self.env.ref("l10n_br_fiscal.document_55"),
            fiscal_operation=self.env.ref("l10n_br_fiscal.fo_venda"),
            fiscal_operation_lines=[self.env.ref("l10n_br_fiscal.fo_venda_venda")],
            document_serie_id=self.empresa_lc_document_55_serie_1,
        )

    def _tax_amounts(self, move):
        return sorted(
            (line.tax_line_id.id, line.account_id.id, line.amount_currency)
            for line in move.line_ids.filtered("tax_line_id")
        )

    def _assert_converted(self, move, taxes):
        self.assertEqual(self._tax_amounts(move), taxes)
        receivable = move.line_ids.filtered(
            lambda line: line.display_type == "payment_term"
        )
        self.assertAlmostEqual(
            sum(receivable.mapped("balance")),
            move.company_currency_id.round(
                sum(receivable.mapped("amount_currency")) / move.invoice_currency_rate
            ),
            delta=0.02,
        )

    def test_rate_changes_keep_the_taxes(self):
        move = self._invoice()
        taxes = self._tax_amounts(move)
        self.assertTrue(
            move.line_ids.filtered("tax_line_id.deductible"),
            "the invoice has deductible tax lines",
        )
        with Form(move) as form:
            form.invoice_currency_rate = 0.25
        self._assert_converted(move, taxes)
        move.refresh_invoice_currency_rate()
        self._assert_converted(move, taxes)
        with Form(move) as form:
            form.invoice_currency_rate = 0.19
        self._assert_converted(move, taxes)
        move.action_post()
        self._assert_converted(move, taxes)
