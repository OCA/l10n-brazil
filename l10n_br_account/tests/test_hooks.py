# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import unittest

from odoo import Command, fields
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPostInitHookDemoCompany(TransactionCase):
    """The post_init_hook moves the demo main company to Brazil: the taxes
    the generic chart of accounts created before must follow it (#5831)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if not cls.env.ref("base.module_l10n_br_account").demo:
            raise unittest.SkipTest("Needs the demo data of l10n_br_account")
        cls.company = cls.env.ref("base.main_company")
        cls.brazil = cls.env.ref("base.br")
        cls.generic_taxes = (
            cls.env["account.tax"]
            .with_context(active_test=False)
            .search(
                [
                    ("company_id", "=", cls.company.id),
                    ("fiscal_tax_ids", "=", False),
                    ("type_tax_use", "in", ("sale", "purchase")),
                    ("amount_type", "=", "percent"),
                    ("amount", "=", 15),
                ]
            )
        )

    def test_demo_company_taxes_are_brazilian(self):
        """No tax or tax group of the demo company keeps a foreign country."""
        self.assertEqual(self.company.account_fiscal_country_id, self.brazil)
        taxes = (
            self.env["account.tax"]
            .with_context(active_test=False)
            .search([("company_id", "=", self.company.id)])
        )
        self.assertTrue(self.generic_taxes)
        self.assertEqual(taxes.country_id, self.brazil)
        self.assertEqual(taxes.tax_group_id.country_id, self.brazil)

    def test_post_entry_with_generic_purchase_tax(self):
        """An entry of the demo company using a tax of the generic chart of
        accounts can be posted, like the expenses of project_hr_expense."""
        purchase_tax = self.generic_taxes.filtered(
            lambda tax: tax.type_tax_use == "purchase"
        )[:1]
        self.assertTrue(purchase_tax)
        journal = self.env["account.journal"].search(
            [("company_id", "=", self.company.id), ("type", "=", "purchase")],
            limit=1,
        )
        bill = (
            self.env["account.move"]
            .with_company(self.company)
            .create(
                {
                    "move_type": "in_invoice",
                    "partner_id": self.env.ref("base.res_partner_12").id,
                    "invoice_date": fields.Date.today(),
                    "journal_id": journal.id,
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "name": "Demo expense",
                                "quantity": 1,
                                "price_unit": 100,
                                "tax_ids": [Command.set(purchase_tax.ids)],
                            }
                        )
                    ],
                }
            )
        )
        bill.action_post()
        self.assertEqual(bill.state, "posted")
