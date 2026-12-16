# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models


class AccountMove(models.Model):
    _inherit = "account.move"

    def _post_import_move_link(self, fiscal_document):
        """Link DF-e lines that the purchase reference left open.

        ``l10n_br_purchase`` matches the order name or vendor reference and
        the item position. A supplier ``xPed`` stored on the purchase line,
        a service line without ``xPed`` and a single matching product stay
        for this module. A line already linked is kept.
        """
        res = super()._post_import_move_link(fiscal_document)
        wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        for move in self.filtered(
            lambda move: move.move_type in ("in_invoice", "in_refund")
        ):
            wizard._link_purchase_order_lines(move, fiscal_document)
        return res
