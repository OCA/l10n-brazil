# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import date

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestContractPisCofinsSunsetBlock(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        cls.pis_cofins = cls.env.ref("l10n_br_fiscal.tax_pis_outros") | cls.env.ref(
            "l10n_br_fiscal.tax_cofins_outros"
        )
        cls.fsc_op_line_sale = cls.env.ref("l10n_br_fiscal.fo_venda_venda")

    def _contract(self, taxes):
        return self.env["contract.contract"].new(
            {
                "contract_line_ids": [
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
        contract = self._contract(self.pis_cofins)
        with self.assertRaises(UserError):
            contract._check_pis_cofins_sunset_block(date(2027, 1, 21))

    def test_not_blocked_when_flag_disabled(self):
        self.company.pis_cofins_sunset_block = False
        contract = self._contract(self.pis_cofins)
        contract._check_pis_cofins_sunset_block(date(2027, 1, 21))

    def test_not_blocked_before_sunset(self):
        self.company.pis_cofins_sunset_block = True
        contract = self._contract(self.pis_cofins)
        contract._check_pis_cofins_sunset_block(date(2026, 12, 31))
