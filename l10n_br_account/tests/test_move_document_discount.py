# Copyright (C) 2023-Today - Engenere (<https://engenere.one>).
# author Felipe Motter Pereira <felipe@engenere.one>
# author Antônio Neto <neto@engenere.one>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from datetime import UTC, datetime, time, timedelta

from lxml import etree
from zoneinfo import ZoneInfo

from odoo import Command
from odoo.tests import TransactionCase

from odoo.addons.l10n_br_fiscal.constants.fiscal import DOCUMENT_ISSUER_PARTNER
from odoo.addons.l10n_br_fiscal.tests.tools import load_fiscal_fixture_files


class TestInvoiceDatesAndDiscount(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        load_fiscal_fixture_files(cls.env)
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        companies = cls.env["res.company"].search([])
        cls.env.user.company_ids = [Command.set(companies.ids)]
        cls.env.user.company_id = cls.company
        cls.invoice_account_id = cls.env["account.account"].create(
            {
                "company_ids": [Command.set(cls.company.ids)],
                "account_type": "asset_receivable",
                "code": "RECTEST",
                "name": "Test receivable account",
                "reconcile": True,
            }
        )
        cls.invoice_journal = cls.env["account.journal"].create(
            {
                "company_id": cls.company.id,
                "name": "Invoice Journal - (test)",
                "code": "INVTEST",
                "type": "sale",
            }
        )
        cls.invoice_line_account_id = cls.env["account.account"].create(
            {
                "company_ids": [Command.set(cls.company.ids)],
                "account_type": "income",
                "code": "705070",
                "name": "Product revenue account (test)",
            }
        )
        cls.fiscal_operation_id = cls.env.ref("l10n_br_fiscal.fo_venda")
        cls.fiscal_operation_id.deductible_taxes = True
        cls.fiscal_operation_line = cls.env.ref("l10n_br_fiscal.fo_venda_revenda")
        product = cls.env.ref("product.product_product_7")
        partner = cls.env.ref("base.res_partner_3")
        invoice_line_vals = [
            Command.create(
                {
                    "account_id": cls.invoice_line_account_id.id,
                    "fiscal_operation_line_id": cls.fiscal_operation_line.id,
                    "product_id": product.id,
                    "quantity": 1,
                    "price_unit": 1000.0,
                    "discount_value": 100.0,
                }
            )
        ]

        cls.move_id = (
            cls.env["account.move"]
            .with_context(check_move_validity=False)
            .create(
                {
                    "company_id": cls.company.id,
                    "partner_id": partner.id,
                    "document_type_id": cls.env.ref("l10n_br_fiscal.document_55").id,
                    "document_serie_id": cls.env.ref(
                        "l10n_br_fiscal.empresa_lc_document_55_serie_1"
                    ).id,
                    "journal_id": cls.invoice_journal.id,
                    "invoice_user_id": cls.env.user.id,
                    "fiscal_operation_id": cls.fiscal_operation_id.id,
                    "move_type": "out_invoice",
                    "currency_id": cls.company.currency_id.id,
                    "invoice_line_ids": invoice_line_vals,
                }
            )
        )

    def test_document_date(self):
        self.move_id.issuer = DOCUMENT_ISSUER_PARTNER
        user_tz = ZoneInfo(self.env.user.tz or "UTC")
        original_date = datetime.combine(datetime.now(user_tz).date(), time.min)
        original_date_in_user_tz = (
            original_date.replace(tzinfo=user_tz).astimezone(UTC).replace(tzinfo=None)
        )
        original_date_without_time = original_date_in_user_tz.date()

        self.move_id.invoice_date = original_date.date()

        self.assertEqual(
            self.move_id.fiscal_document_id.document_date.date(),
            original_date_without_time,
            "Computed document date is incorrect",
        )

    def test_inverse_document_date(self):
        self.move_id.issuer = DOCUMENT_ISSUER_PARTNER
        new_date = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)
        self.move_id.fiscal_document_id.document_date = new_date

        self.assertEqual(
            self.move_id.invoice_date,
            new_date.date(),
            "Inverse computed invoice date is incorrect",
        )

    def test_date_in_out(self):
        self.move_id.issuer = DOCUMENT_ISSUER_PARTNER
        user_tz = ZoneInfo(self.env.user.tz or "UTC")
        original_date = datetime.combine(datetime.now(user_tz).date(), time.min)
        original_date_in_user_tz = (
            original_date.replace(tzinfo=user_tz).astimezone(UTC).replace(tzinfo=None)
        )
        original_date_without_time = original_date_in_user_tz.date()
        self.move_id.date = original_date.date()

        self.assertEqual(
            self.move_id.fiscal_document_id.date_in_out.date(),
            original_date_without_time,
            "Computed date in out is incorrect",
        )

    def test_inverse_date_in_out(self):
        self.move_id.issuer = DOCUMENT_ISSUER_PARTNER
        new_date = datetime.now(UTC).replace(tzinfo=None) - timedelta(days=2)
        self.move_id.fiscal_document_id.date_in_out = new_date
        self.assertEqual(
            self.move_id.date,
            new_date.date(),
            "Inverse computed account date is incorrect",
        )

    def test_discount(self):
        line = self.move_id.invoice_line_ids
        self.assertEqual(line.price_unit, 1000)
        self.assertEqual(line.quantity, 1)
        self.assertEqual(line.discount_value, 100)
        self.assertEqual(line.discount, 10)
        self.assertEqual(line.price_subtotal, 900)

    def test_get_view_cache_follows_fiscal_detail_group(self):
        """The cached form view must follow the fiscal detail group of the user."""
        users = self.env["res.users"]
        for login, groups in (
            ("l10n_br_account_view_inline", ["account.group_account_invoice"]),
            (
                "l10n_br_account_view_popup",
                [
                    "account.group_account_invoice",
                    "l10n_br_account.group_line_fiscal_detail",
                ],
            ),
        ):
            users |= users.create(
                {
                    "name": login,
                    "login": login,
                    "company_id": self.company.id,
                    "company_ids": [Command.set(self.company.ids)],
                    "groups_id": [Command.set([self.env.ref(g).id for g in groups])],
                }
            )
        self.env.registry.clear_cache("templates")
        modes = []
        for user in users:
            arch = (
                self.env["account.move"]
                .with_user(user)
                .with_company(self.company)
                .get_view(view_type="form")["arch"]
            )
            node = etree.fromstring(arch).xpath(
                "//field[@name='invoice_line_ids']/list"
            )[0]
            modes.append(node.get("editable"))
        self.assertNotEqual(modes[0], "")
        self.assertEqual(modes[1], "")
