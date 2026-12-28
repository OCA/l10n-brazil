# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import models
from odoo.tools import float_compare


class AccountMove(models.Model):
    _inherit = "account.move"

    def _post_import_move_link(self, fiscal_document):
        """Link DF-e lines that the purchase reference left open.

        ``l10n_br_purchase`` matches the order name, the vendor reference and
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

    def _match_imported_fiscal_lines(self, fiscal_document):
        """Keep the bill lines of a split the note still covers."""
        matches, unmatched_bill, unmatched_fiscal = (
            super()._match_imported_fiscal_lines(fiscal_document)
        )
        kept = self._dfe_allocation_invoice_lines(fiscal_document)
        if not kept:
            return matches, unmatched_bill, unmatched_fiscal
        matched_bill = self.env["account.move.line"]
        for bill_line, _fiscal in matches:
            matched_bill |= bill_line
        unused_kept = (kept - matched_bill).sorted(
            key=lambda line: (line.sequence, line.id)
        )
        for fiscal_line, bill_line in zip(
            unmatched_fiscal.sorted("id"), unused_kept, strict=False
        ):
            matches.append((bill_line, fiscal_line))
            matched_bill |= bill_line
            unmatched_fiscal -= fiscal_line
        unmatched_bill -= kept
        return matches, unmatched_bill, unmatched_fiscal

    def _dfe_allocation_invoice_lines(self, fiscal_document):
        """Bill lines that already split the items of this note."""
        self.ensure_one()
        if not fiscal_document:
            return self.env["account.move.line"]
        if len(fiscal_document.fiscal_line_ids) == 1:
            return self._dfe_single_allocation_invoice_lines(fiscal_document)
        return self._dfe_goods_group_invoice_lines(fiscal_document)

    def _dfe_single_allocation_invoice_lines(self, fiscal_document):
        """Bill lines that already split the single item of this note."""
        invoice_lines = self._importable_invoice_lines()
        if len(invoice_lines) < 2 or "purchase_line_id" not in invoice_lines._fields:
            return self.env["account.move.line"]
        purchase_lines = invoice_lines.purchase_line_id.filtered("product_id")
        if len(purchase_lines) < 2 or len(purchase_lines) != len(invoice_lines):
            return self.env["account.move.line"]
        if len(purchase_lines.order_id) != 1:
            return self.env["account.move.line"]
        order = purchase_lines.order_id
        kinds = {order._dfe_line_kind(line.product_id) for line in purchase_lines}
        if len(kinds) != 1 or False in kinds:
            return self.env["account.move.line"]
        fiscal_line = fiscal_document.fiscal_line_ids
        xml_amount = fiscal_line.price_gross or (
            (fiscal_line.quantity or 0.0) * (fiscal_line.price_unit or 0.0)
        )
        purchase_total = sum(purchase_lines.mapped("price_subtotal"))
        precision = self.currency_id.decimal_places or 2
        if float_compare(purchase_total, xml_amount, precision_digits=precision):
            return self.env["account.move.line"]
        if "goods" in kinds and not order._dfe_quantities_match(
            purchase_lines, fiscal_line.quantity
        ):
            return self.env["account.move.line"]
        return invoice_lines

    def _dfe_goods_group_invoice_lines(self, fiscal_document):
        """Bill lines that already follow the matching goods groups."""
        invoice_lines = self._importable_invoice_lines()
        if len(invoice_lines) < 2 or "purchase_line_id" not in invoice_lines._fields:
            return self.env["account.move.line"]
        purchase_lines = invoice_lines.purchase_line_id.filtered("product_id")
        if len(purchase_lines) < 2 or len(purchase_lines) != len(invoice_lines):
            return self.env["account.move.line"]
        if len(purchase_lines.order_id) != 1:
            return self.env["account.move.line"]
        order = purchase_lines.order_id
        packed = order._dfe_goods_allocation_map(
            fiscal_document.fiscal_line_ids, purchase_lines
        )
        if len(packed) != len(invoice_lines):
            return self.env["account.move.line"]
        if not order._dfe_goods_groups_need_allocation(
            fiscal_document.fiscal_line_ids, packed
        ):
            return self.env["account.move.line"]
        return invoice_lines
