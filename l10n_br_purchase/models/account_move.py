# Copyright (C) 2020  Magno Costa - Akretion
# Copyright (C) 2020  Renato Lima - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import api, models


class AccountMove(models.Model):
    _inherit = "account.move"

    @api.onchange("purchase_vendor_bill_id", "purchase_id")
    def _onchange_purchase_auto_complete(self):
        if self.purchase_id:
            if self.purchase_id.fiscal_operation_id:
                self.fiscal_operation_id = self.purchase_id.fiscal_operation_id
                if not self.document_type_id:
                    # Testes não passam por aqui, qual seria esse caso de uso?
                    # Porque se não houver o codigo pode ser removido
                    self.document_type_id = self.company_id.document_type_id
        return super()._onchange_purchase_auto_complete()

    def _post_import_move_link(self, fiscal_document):
        """Link imported vendor bill lines to an unambiguous purchase line."""
        res = super()._post_import_move_link(fiscal_document)
        for move in self.filtered(
            lambda move: move.move_type in ("in_invoice", "in_refund")
        ):
            move._link_imported_purchase_lines()
        return res

    def _link_imported_purchase_lines(self):
        """Use the persistent order reference without overwriting existing links."""
        self.ensure_one()
        lines = self.invoice_line_ids
        existing_targets = lines.mapped("purchase_line_id")
        line_targets = []
        for line in lines.filtered(
            lambda line: (
                line.display_type == "product"
                and not line.purchase_line_id
                and line.product_id
                and line.partner_order
                and line.partner_order_line
            )
        ):
            target = self._match_imported_purchase_line(line)
            if target:
                line_targets.append((line, target))

        target_ids = [target.id for _line, target in line_targets]
        for line, target in line_targets:
            if target_ids.count(target.id) > 1 or target in existing_targets:
                continue
            line.purchase_line_id = target

    def _match_imported_purchase_line(self, invoice_line):
        """Resolve one line by order reference, item position and product."""
        self.ensure_one()
        invoice_line.ensure_one()
        position = self._imported_purchase_item_position(
            invoice_line.partner_order_line
        )
        if not position:
            return self.env["purchase.order.line"]

        reference = invoice_line.partner_order.strip()
        partner = self.partner_id.commercial_partner_id
        partner_ids = (partner | partner.child_ids | self.partner_id).ids
        orders = self.env["purchase.order"].search(
            [
                ("company_id", "=", self.company_id.id),
                ("partner_id", "in", partner_ids),
                ("state", "in", ("purchase", "done")),
                "|",
                ("name", "=", reference),
                ("partner_ref", "=", reference),
            ]
        )
        candidates = self.env["purchase.order.line"]
        for order in orders:
            order_lines = order.order_line.filtered(
                lambda line: not line.display_type
            ).sorted(key=lambda line: (line.sequence, line.id))
            if position > len(order_lines):
                continue
            target = order_lines[position - 1]
            if target.product_id != invoice_line.product_id:
                continue
            if target.qty_invoiced >= target.product_qty:
                continue
            candidates |= target
        return candidates if len(candidates) == 1 else candidates.browse()

    @staticmethod
    def _imported_purchase_item_position(reference):
        """Normalize nItemPed values such as 1 and 001 to the same position."""
        try:
            position = int(str(reference or "").strip())
        except (TypeError, ValueError):
            return 0
        return max(0, position)
