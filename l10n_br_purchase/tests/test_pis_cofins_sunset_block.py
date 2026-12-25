# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestPurchaseOrderPisCofinsSunsetBlock(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.pis_cofins = cls.env.ref("l10n_br_fiscal.tax_pis_outros") | cls.env.ref(
            "l10n_br_fiscal.tax_cofins_outros"
        )
        cls.fsc_op_line_purchase = cls.env.ref("l10n_br_fiscal.fo_compras_compras")

    def _order(self, date_order, taxes):
        return self.env["purchase.order"].new(
            {
                "date_order": date_order,
                "order_line": [
                    Command.create(
                        {
                            "fiscal_operation_line_id": self.fsc_op_line_purchase.id,
                            "fiscal_tax_ids": [Command.set(taxes.ids)],
                        }
                    )
                ],
            }
        )

    def test_blocked_when_flag_enabled(self):
        self.company.pis_cofins_sunset_block = True
        order = self._order(date(2027, 1, 21), self.pis_cofins)
        with self.assertRaises(UserError):
            order._check_pis_cofins_sunset_block()

    def test_not_blocked_when_flag_disabled(self):
        self.company.pis_cofins_sunset_block = False
        order = self._order(date(2027, 1, 21), self.pis_cofins)
        order._check_pis_cofins_sunset_block()

    def test_not_blocked_before_sunset(self):
        self.company.pis_cofins_sunset_block = True
        order = self._order(date(2026, 12, 31), self.pis_cofins)
        order._check_pis_cofins_sunset_block()
