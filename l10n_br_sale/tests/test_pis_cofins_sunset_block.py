# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date, datetime
from unittest import mock

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSaleOrderPisCofinsSunsetBlock(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.pis_cofins = cls.env.ref("l10n_br_fiscal.tax_pis_outros") | cls.env.ref(
            "l10n_br_fiscal.tax_cofins_outros"
        )
        cls.fsc_op_line_sale = cls.env.ref("l10n_br_fiscal.fo_venda_venda")
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente1_sp")

    def _order(self, date_order, taxes):
        return self.env["sale.order"].new(
            {
                "date_order": date_order,
                "order_line": [
                    Command.create(
                        {
                            "fiscal_operation_line_id": self.fsc_op_line_sale.id,
                            "fiscal_tax_ids": [Command.set(taxes.ids)],
                        }
                    )
                ],
            }
        )

    def test_blocked_when_flag_enabled(self):
        self.company.pis_cofins_sunset_block = True
        order = self._order(date(2027, 3, 15), self.pis_cofins)
        with self.assertRaises(UserError):
            order._check_pis_cofins_sunset_block()

    def test_not_blocked_when_flag_disabled(self):
        self.company.pis_cofins_sunset_block = False
        order = self._order(date(2027, 3, 15), self.pis_cofins)
        order._check_pis_cofins_sunset_block()

    def test_not_blocked_before_sunset(self):
        self.company.pis_cofins_sunset_block = True
        order = self._order(date(2026, 12, 31), self.pis_cofins)
        order._check_pis_cofins_sunset_block()

    def test_blocked_on_confirm_when_now_is_after_sunset(self):
        """A quotation from 2026 confirmed in 2027 is blocked: the core
        resets date_order to now on confirmation, so action_confirm must
        check against now, not the old date_order."""
        self.company.pis_cofins_sunset_block = True
        order = self.env["sale.order"].create(
            {
                "company_id": self.company.id,
                "partner_id": self.partner.id,
                "date_order": datetime(2026, 12, 1),
                "order_line": [
                    Command.create(
                        {
                            "name": "Test line",
                            "fiscal_operation_line_id": self.fsc_op_line_sale.id,
                            "fiscal_tax_ids": [Command.set(self.pis_cofins.ids)],
                        }
                    )
                ],
            }
        )
        with (
            mock.patch.object(
                fields.Datetime,
                "now",
                return_value=datetime(2027, 3, 15),
            ),
            self.assertRaises(UserError),
        ):
            order.action_confirm()
