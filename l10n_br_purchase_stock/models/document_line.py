# Copyright (C) 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


class FiscalDocumentLine(models.Model):
    _inherit = "l10n_br_fiscal.document.line"

    def _get_creditability_stock_moves(self):
        """A bill generated from the purchase order links its lines to the
        order lines, not to the moves: the receipts of the order line are the
        moves that value what the bill charges. A return is not one of them."""
        moves = super()._get_creditability_stock_moves()
        receipts = self.account_line_ids.purchase_line_id.move_ids.filtered(
            lambda move: move.state != "cancel"
            and move._is_in()
            and not move.origin_returned_move_id
        )
        return moves | receipts
