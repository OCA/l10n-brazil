# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestAccountMovePisCofinsSunsetBlock(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.pis_cofins = cls.env.ref("l10n_br_fiscal.tax_pis_outros") | cls.env.ref(
            "l10n_br_fiscal.tax_cofins_outros"
        )

    def _invoice(self, move_type, invoice_date, taxes):
        return self.env["account.move"].new(
            {
                "move_type": move_type,
                "invoice_date": invoice_date,
                "invoice_line_ids": [
                    Command.create({"fiscal_tax_ids": [Command.set(taxes.ids)]})
                ],
            }
        )

    def test_blocked_when_flag_enabled(self):
        self.company.pis_cofins_sunset_block = True
        invoice = self._invoice("out_invoice", date(2027, 1, 21), self.pis_cofins)
        with self.assertRaises(UserError):
            invoice._check_pis_cofins_sunset_block()

    def test_not_blocked_when_flag_disabled(self):
        self.company.pis_cofins_sunset_block = False
        invoice = self._invoice("out_invoice", date(2027, 1, 21), self.pis_cofins)
        invoice._check_pis_cofins_sunset_block()

    def test_not_blocked_before_sunset(self):
        self.company.pis_cofins_sunset_block = True
        invoice = self._invoice("out_invoice", date(2026, 12, 31), self.pis_cofins)
        invoice._check_pis_cofins_sunset_block()

    def test_vendor_bill_blocked_when_flag_enabled(self):
        self.company.pis_cofins_sunset_block = True
        invoice = self._invoice("in_invoice", date(2027, 1, 21), self.pis_cofins)
        with self.assertRaises(UserError):
            invoice._check_pis_cofins_sunset_block()

    def test_invoice_line_lock_uses_invoice_date(self):
        self.company.pis_cofins_sunset_block = True
        invoice = self._invoice("out_invoice", date(2027, 1, 1), self.pis_cofins)
        self.assertTrue(invoice.invoice_line_ids.pis_cofins_locked)
        previous = self._invoice("out_invoice", date(2026, 12, 31), self.pis_cofins)
        self.assertFalse(previous.invoice_line_ids.pis_cofins_locked)
