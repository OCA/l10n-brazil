# Copyright (C) 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import models

from odoo.addons.l10n_br_fiscal.constants.fiscal import FISCAL_IN
from odoo.addons.l10n_br_fiscal.models.tax_creditability_mixin import (
    CREDITABLE_TAX_DOMAINS,
)


class FiscalDocumentLine(models.Model):
    _inherit = "l10n_br_fiscal.document.line"

    def _get_creditability_stock_moves(self):
        """The stock moves this line bills: they are what values the stock, so
        their decision is the one the ledger must book. Meant to be extended
        by the modules that know another path from a bill line to its moves
        (the purchase order line)."""
        self.ensure_one()
        return self.account_line_ids.move_line_ids.filtered(
            lambda move: move.state != "cancel"
        )

    def _get_tax_creditability_map(self):
        """The creditability the stock moves of the line recorded, when there
        are some, instead of the one derived from the rules at call time.

        The layer of the receipt is valued from the decision recorded on the
        move, a manual one included, so the bill must book the same taxes as
        credit: a different map would leave the difference in the transitory
        stock account. A tax is a credit only when every move credits it.
        """
        tax_map = super()._get_tax_creditability_map()
        if self.cfop_id.type_in_out != FISCAL_IN:
            return tax_map
        moves = self._get_creditability_stock_moves()
        if not moves:
            return tax_map
        recorded = [move._get_stock_cost_tax_map() for move in moves]
        return {
            domain: "credit"
            if all(move_map[domain] == "credit" for move_map in recorded)
            else "cost"
            for domain in CREDITABLE_TAX_DOMAINS
        }
