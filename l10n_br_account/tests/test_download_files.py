# Copyright 2026 KMEE (Ygor Carvalho <ygor.carvalho@kmee.com.br>)
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import Command
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDownloadFilesFromInvoice(TransactionCase):
    """No chart of accounts here: what reaches an invoice is tested in
    TestMoveWorkflow, which already pays for one."""

    def test_the_list_buttons_need_the_fiscal_user(self):
        """The XML belongs to the fiscal event, which a billing user cannot
        read, so the buttons of the invoice list are for fiscal users only."""
        company = self.env.company
        billing = self.env["res.users"].create(
            {
                "name": "Billing only",
                "login": "billing_only_download",
                "company_id": company.id,
                "company_ids": [Command.set(company.ids)],
                "groups_id": [
                    Command.set([self.env.ref("account.group_account_invoice").id])
                ],
            }
        )
        view = self.env.ref("account.view_invoice_tree")
        arch = (
            self.env["account.move"]
            .with_user(billing)
            .with_context(allowed_company_ids=company.ids)
            .get_views([(view.id, "list")])["views"]["list"]["arch"]
        )
        self.assertNotIn("action_download_xml", arch)
