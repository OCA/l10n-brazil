# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import Command, _, fields, models
from odoo.exceptions import UserError


class DocumentImportWizard(models.TransientModel):
    _inherit = "l10n_br_fiscal.document.import.wizard"

    def action_import_purchase_order(self):
        """Create the purchase order, the vendor bill and the fiscal document.

        The bill is created the same way as Import Account Move, so the
        fiscal document comes from the XML. The purchase order is linked
        to that bill. A draft bill already imported is reused. A second
        call opens the purchase order already linked to the inbox.
        """
        self.ensure_one()
        if self.issuer_cnpj and self.fiscal_operation_type == "out":
            raise UserError(
                _("A purchase order can only be imported for an incoming document.")
            )
        if self.file and not (self.document_key or "").replace(" ", ""):
            # The form onchange is a UI contract. Filling the wizard here
            # is what reads the file and sets the key before the inbox lookup.
            self._fill_wizard_from_binding()
        inbox = self._purchase_inbox()
        if inbox:
            orders = inbox._open_purchase_orders()
            if orders:
                return inbox._action_open_purchase_orders(orders)
            reason = inbox._get_purchase_block_reason()
            if reason:
                raise UserError(reason)
            cited = inbox._action_for_cited_purchase_orders()
            if cited:
                return cited
        fiscal_document = self._fiscal_document_for_purchase()
        move = self._vendor_bill_for_purchase(fiscal_document)
        orders = self._create_purchase_order_from_bill(move, fiscal_document, inbox)
        if inbox:
            return inbox._action_open_purchase_orders(orders)
        if len(orders) == 1:
            return self._action_open_purchase_order(orders)
        return self.env["l10n_br_fiscal_dfe.document"]._action_open_purchase_orders(
            orders
        )

    def _fiscal_document_for_purchase(self):
        """Reuse the imported fiscal document, or create it from the XML.

        Parsing again is only needed when the document does not exist yet.
        An existing document already holds the mapped product. Creating the
        wizard does not read the file: that onchange runs in the form only.
        """
        key = (self.document_key or "").replace(" ", "")
        if key:
            self._find_existing_document()
        if self.document_id:
            return self.document_id
        if self.file and not self.document_type:
            self._fill_wizard_from_binding()
        if self.document_id:
            return self.document_id
        _binding, document = self._import_edoc()
        return document

    def _purchase_inbox(self):
        key = (self.document_key or "").replace(" ", "")
        if not key:
            return self.env["l10n_br_fiscal_dfe.document"]
        return self.env["l10n_br_fiscal_dfe.document"].search(
            [
                ("access_key", "=", key),
                ("company_id", "=", self.company_id.id),
            ],
            limit=1,
        )

    def _vendor_bill_for_purchase(self, fiscal_document):
        """Return the draft vendor bill, creating it from the XML when missing."""
        bills = fiscal_document.move_ids.filtered(
            lambda move: move.move_type in ("in_invoice", "in_refund")
            and move.state != "cancel"
            and move.company_id == fiscal_document.company_id
        )
        posted = bills.filtered(lambda move: move.state == "posted")
        if posted:
            raise UserError(fiscal_document._vendor_bill_import_block_reason())
        if bills:
            return bills[:1]
        fiscal_document._check_document_import()
        move_form = self.env["account.move"].import_fiscal_document(
            fiscal_document,
            move_type="in_invoice",
        )
        return self.env["account.move"].browse(move_form.id)

    def _create_purchase_order_from_bill(self, move, fiscal_document, inbox):
        lines = move.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
            and not line.purchase_line_id
        )
        if not lines:
            linked = move.invoice_line_ids.purchase_line_id.order_id
            if linked:
                return linked
        missing = lines.filtered(lambda line: not line.product_id)
        if not lines or missing:
            names = ", ".join(line.name or _("Item") for line in missing) or _("Item")
            raise UserError(_("Map a product for: %(names)s") % {"names": names})
        operation = move.fiscal_operation_id
        if operation.fiscal_type not in ("purchase", "other", "purchase_refund"):
            operation = move.company_id.purchase_fiscal_operation_id
        ordered_on = self._purchase_order_date(inbox, fiscal_document)
        order = (
            self.env["purchase.order"]
            .with_company(move.company_id)
            .create(
                {
                    "partner_id": move.partner_id.id,
                    "company_id": move.company_id.id,
                    "currency_id": move.currency_id.id,
                    "fiscal_operation_id": operation.id,
                    "dfe_document_ids": [Command.link(inbox.id)] if inbox else False,
                    "partner_ref": fiscal_document.document_number
                    or fiscal_document.document_key,
                    "origin": fiscal_document.document_key,
                    "date_order": ordered_on,
                    "order_line": [
                        Command.create(
                            self._purchase_line_vals(line, operation, ordered_on)
                        )
                        for line in lines
                    ],
                }
            )
        )
        for position, (order_line, invoice_line) in enumerate(
            zip(order.order_line, lines, strict=True), start=1
        ):
            # The purchase compute replaces the XML price and maps the
            # operation taxes while the line is created. Put the bill
            # price, description and DF-e taxes back, then link the lines.
            order_line.write(
                {
                    "price_unit": invoice_line.price_unit,
                    "name": invoice_line.name,
                }
            )
            order_line._apply_dfe_fiscal_taxes(self._dfe_fiscal_taxes(invoice_line))
            invoice_line.purchase_line_id = order_line
            fiscal_line = invoice_line.fiscal_document_line_id
            if fiscal_line and "partner_order" in fiscal_line._fields:
                fiscal_line.write(
                    {
                        "partner_order": order.name,
                        "partner_order_line": str(position),
                    }
                )
        if not move.invoice_origin:
            move.invoice_origin = order.name
        return order

    def _dfe_fiscal_taxes(self, invoice_line):
        """Taxes the bill shows for this DF-e line.

        The imported fiscal line is the source. The invoice line is the
        same set when the bill was created from that document.
        """
        fiscal_line = invoice_line.fiscal_document_line_id
        if fiscal_line and fiscal_line.fiscal_tax_ids:
            return fiscal_line.fiscal_tax_ids
        return invoice_line.fiscal_tax_ids

    def _purchase_order_date(self, inbox, fiscal_document):
        """Date the order from the DF-e emission date.

        The inbox carries the emission datetime of the distributed
        document. A bill imported without that inbox uses the fiscal
        document date. An empty date keeps today.
        """
        ordered_on = inbox.document_emission_date if inbox else False
        if not ordered_on and fiscal_document:
            ordered_on = fiscal_document.document_date
        return ordered_on or fields.Datetime.now()

    def _purchase_line_vals(self, invoice_line, operation, ordered_on):
        uom = invoice_line.product_uom_id or invoice_line.product_id.uom_po_id
        return {
            "product_id": invoice_line.product_id.id,
            "name": invoice_line.name or invoice_line.product_id.display_name,
            "product_qty": invoice_line.quantity,
            "price_unit": invoice_line.price_unit,
            "product_uom": uom.id,
            "fiscal_operation_id": operation.id,
            "date_planned": ordered_on,
        }

    def _dfe_purchase_line_taxes(self):
        """Tax recordsets in the same order as the purchase preview lines.

        NFS-e reuses the national import matcher. NF-e only stores the
        ICMS and IPI percents on the preview product, so those are the
        rates that can be kept before a fiscal document exists.
        """
        self.ensure_one()
        if (
            self.document_type == "55"
            and "imported_products_ids" in self._fields
            and self.imported_products_ids
        ):
            return [
                self._taxes_from_nfe_product(product)
                for product in self.imported_products_ids
            ]
        if self.document_type == "SE" and self.file and hasattr(self, "_nfse_tax_vals"):
            return [self._taxes_from_nfse_binding(self._parse_file())]
        return []

    def _taxes_from_nfse_binding(self, binding):
        commands = self._nfse_tax_vals(binding).get("fiscal_tax_ids") or []
        return self._taxes_from_commands(commands)

    def _taxes_from_nfe_product(self, product):
        taxes = self.env["l10n_br_fiscal.tax"]
        pairs = (
            ("l10n_br_fiscal.tax_group_icms", product.icms_percent),
            ("l10n_br_fiscal.tax_group_ipi", product.ipi_percent),
        )
        for xmlid, percent in pairs:
            taxes |= self._tax_by_group_percent(xmlid, self._percent_amount(percent))
        return taxes

    def _taxes_from_commands(self, commands):
        tax_ids = []
        for command in commands:
            if command[0] == Command.SET:
                tax_ids.extend(command[2])
            elif command[0] == Command.LINK:
                tax_ids.append(command[1])
        return self.env["l10n_br_fiscal.tax"].browse(tax_ids)

    def _tax_by_group_percent(self, xmlid, percent):
        group = self.env.ref(xmlid, raise_if_not_found=False)
        if not group or not percent:
            return self.env["l10n_br_fiscal.tax"]
        return self.env["l10n_br_fiscal.tax"].search(
            [
                ("tax_group_id", "=", group.id),
                ("percent_amount", "=", percent),
                ("percent_reduction", "=", 0.0),
            ],
            limit=1,
        )

    @staticmethod
    def _percent_amount(value):
        if value in (None, False, ""):
            return 0.0
        try:
            return float(str(value).replace(",", "."))
        except ValueError:
            return 0.0

    def _link_purchase_order_lines(self, move, fiscal_document):
        """Link bill lines when one purchase order is the target.

        ``account.move._post_import_move_link`` calls this after
        ``l10n_br_purchase`` has matched the order name, the vendor
        reference and the item position. What remains uses the ``xPed``
        stored on the purchase line. An NFS-e without ``xPed`` uses the
        supplier's single open line. A line already linked or already
        invoiced stays out. Amount is not a match.
        """
        if not move or not fiscal_document:
            return move
        linked = self.env["purchase.order"]
        if "purchase_line_id" in move.invoice_line_ids._fields:
            linked = move.invoice_line_ids.purchase_line_id.order_id
        if len(linked) == 1:
            linked._apply_dfe_purchase_products(move)
            linked._split_dfe_allocation(move)
            linked._link_dfe_bill_lines(move)
            return move
        cited = self._purchase_orders_cited_by_document(move, fiscal_document)
        if len(cited) == 1:
            cited._apply_dfe_purchase_products(move)
            cited._split_dfe_allocation(move)
            cited._link_dfe_bill_lines(move)
            return move
        if cited:
            return move
        order = self._sole_open_purchase_order(move)
        if order:
            order._apply_dfe_purchase_products(move)
            order._split_dfe_allocation(move)
            order._link_dfe_bill_lines(move)
            self._link_single_open_service_line(move, order)
        return move

    def _purchase_partner_ids(self, partner):
        commercial = partner.commercial_partner_id
        return (commercial | commercial.child_ids | partner).ids

    def _purchase_orders_cited_by_document(self, move, fiscal_document):
        orders = self.env["purchase.order"]
        if not move.partner_id or not move.company_id:
            return orders
        refs = []
        for fiscal_line in fiscal_document.fiscal_line_ids:
            if "partner_order" not in fiscal_line._fields:
                continue
            ref = (fiscal_line.partner_order or "").strip()
            if ref:
                refs.append(ref)
        if not refs:
            return orders
        partner_ids = self._purchase_partner_ids(move.partner_id)
        lines = self.env["purchase.order.line"].search(
            [
                ("partner_order", "in", refs),
                ("order_id.company_id", "=", move.company_id.id),
                ("order_id.partner_id", "in", partner_ids),
                ("order_id.state", "in", ("purchase", "done")),
            ]
        )
        lines = lines.filtered(
            lambda line: not line.qty_invoiced or line.qty_to_invoice > 0
        )
        orders = lines.order_id
        orders |= self.env["purchase.order"].search(
            [
                ("company_id", "=", move.company_id.id),
                ("partner_id", "in", partner_ids),
                ("state", "in", ("purchase", "done")),
                "|",
                ("name", "in", refs),
                ("partner_ref", "in", refs),
            ]
        )
        return orders

    def _sole_open_purchase_order(self, move):
        """The supplier order when it has the only line still to invoice."""
        if not move.partner_id or not move.company_id:
            return self.env["purchase.order"]
        partner_ids = self._purchase_partner_ids(move.partner_id)
        lines = self.env["purchase.order.line"].search(
            [
                ("order_id.partner_id", "in", partner_ids),
                ("order_id.company_id", "=", move.company_id.id),
                ("order_id.state", "in", ("purchase", "done")),
                ("display_type", "=", False),
            ]
        )
        lines = lines.filtered(
            lambda line: not line.qty_invoiced or line.qty_to_invoice > 0
        )
        if len(lines.order_id) == 1 and len(lines) == 1:
            return lines.order_id
        return self.env["purchase.order"]

    def _link_single_open_service_line(self, move, order):
        """The single open line supplies the product of the bill line.

        The XML price and description stay. Two open lines do not guess.
        """
        invoice_lines = move.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
            and not line.purchase_line_id
        )
        document = order._dfe_document_for_fiscal(move.fiscal_document_id)
        purchase_lines = order._dfe_open_lines_for_document(document)
        if len(invoice_lines) != 1 or len(purchase_lines) != 1:
            return
        invoice_line = invoice_lines
        purchase_line = purchase_lines
        price = invoice_line.price_unit
        name = invoice_line.name
        invoice_line.purchase_line_id = purchase_line
        if invoice_line.product_id != purchase_line.product_id:
            invoice_line.product_id = purchase_line.product_id
            if purchase_line.product_uom:
                invoice_line.product_uom_id = purchase_line.product_uom
        restore = {}
        if name and invoice_line.name != name:
            restore["name"] = name
        if price and invoice_line.price_unit != price:
            restore["price_unit"] = price
        if restore:
            invoice_line.write(restore)

    def _action_open_purchase_order(self, order):
        action = self.env["ir.actions.act_window"]._for_xml_id("purchase.purchase_rfq")
        action.update(
            {
                "view_mode": "form",
                "res_id": order.id,
                "views": [(False, "form")],
            }
        )
        return action
