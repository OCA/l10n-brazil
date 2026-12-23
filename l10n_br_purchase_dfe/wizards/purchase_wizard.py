# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class DfePurchaseWizard(models.TransientModel):
    _name = "l10n_br_fiscal_dfe.purchase.wizard"
    _description = "Generate a purchase order from a DF-e document"

    dfe_document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.document",
        required=True,
        readonly=True,
    )
    purchase_order_id = fields.Many2one(
        comodel_name="purchase.order",
        string="Purchase Order",
        readonly=True,
        help="Draft order filled by this preview. Empty when the preview "
        "creates a new purchase order.",
    )
    company_id = fields.Many2one(
        related="dfe_document_id.company_id",
    )
    currency_id = fields.Many2one(
        related="dfe_document_id.currency_id",
    )
    partner_id = fields.Many2one(
        comodel_name="res.partner",
        string="Supplier",
        required=True,
    )
    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        string="Fiscal Operation",
        domain="[('state', '=', 'approved'), "
        "('fiscal_type', 'in', ('purchase', 'other', 'purchase_refund'))]",
    )
    amount_total = fields.Monetary(
        related="dfe_document_id.document_amount",
        string="Document Total",
    )
    line_ids = fields.One2many(
        comodel_name="l10n_br_fiscal_dfe.purchase.wizard.line",
        inverse_name="wizard_id",
        string="Lines",
    )
    warning = fields.Char(compute="_compute_warning")

    @api.depends(
        "line_ids.product_id",
        "line_ids.name",
        "partner_id",
        "purchase_order_id",
        "purchase_order_id.order_line",
    )
    def _compute_warning(self):
        for wizard in self:
            missing = wizard.line_ids.filtered(lambda line: not line.product_id)
            if not wizard.partner_id:
                wizard.warning = _(
                    "Match the supplier before generating the purchase order."
                )
            elif missing:
                wizard.warning = _("Map a product for: %(names)s") % {
                    "names": ", ".join(missing.mapped("name"))
                }
            elif wizard.purchase_order_id.order_line:
                wizard.warning = _(
                    "Confirming replaces the current purchase order lines."
                )
            else:
                wizard.warning = False

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        document_id = res.get("dfe_document_id") or self.env.context.get(
            "default_dfe_document_id"
        )
        if not document_id:
            return res
        document = self.env["l10n_br_fiscal_dfe.document"].browse(document_id)
        res.update(self._values_from_document(document))
        return res

    @api.model
    def _values_from_document(self, document):
        """Read supplier, operation and preview lines.

        An imported fiscal document already holds the mapped products.
        Parsing the XML again would miss them: an NFS-e only proposes
        the company default service. The XML is used when nothing has
        been imported yet. Nothing is created on the purchase order.
        """
        document.ensure_one()
        fiscal = document.fiscal_document_id
        partner = (fiscal.partner_id if fiscal else False) or document.partner_id
        lines = self._lines_from_fiscal_document(document)
        if not lines:
            import_wizard = self._import_wizard_from_document(document)
            partner = partner or import_wizard.issuer_partner_id
            if "partner_id" in import_wizard._fields and import_wizard.partner_id:
                partner = partner or import_wizard.partner_id
            lines = self._lines_from_import_wizard(import_wizard)
        operation = document.company_id.purchase_fiscal_operation_id
        return {
            "dfe_document_id": document.id,
            "partner_id": partner.id,
            "fiscal_operation_id": operation.id,
            "line_ids": [Command.create(line) for line in lines],
        }

    @api.model
    def _lines_from_fiscal_document(self, document):
        """Preview lines from the fiscal document already imported.

        The product chosen or created at import time lives on these
        lines. A later XML parse does not repeat that mapping.
        """
        fiscal = document.fiscal_document_id
        if not fiscal or not fiscal.fiscal_line_ids:
            return []
        lines = []
        for line in fiscal.fiscal_line_ids:
            product = line.product_id
            uom = line.uom_id or product.uom_po_id
            lines.append(
                {
                    "name": line.name
                    or (product.display_name if product else _("Item")),
                    "product_id": product.id,
                    "quantity": line.quantity or 0.0,
                    "price_unit": line.price_unit or 0.0,
                    "uom_id": uom.id,
                }
            )
        return lines

    @api.model
    def _import_wizard_from_document(self, document):
        complete = document.dfe_ids.filtered(
            lambda item: item.document_type_dfe == "complete"
        )[:1]
        if not complete or not complete.attachment_id:
            raise UserError(
                _(
                    "You can only generate a purchase order when the "
                    "DF-e is completed."
                )
            )
        file_data = complete.attachment_id.with_context(bin_size=False).datas
        wizard = (
            self.env["l10n_br_fiscal.document.import.wizard"]
            .with_company(document.company_id)
            .create(
                {
                    "file": file_data,
                    "company_id": document.company_id.id,
                }
            )
        )
        wizard._fill_wizard_from_binding()
        return wizard

    @api.model
    def _lines_from_import_wizard(self, wizard):
        if wizard.document_type == "55" and "imported_products_ids" in wizard._fields:
            return [
                self._line_from_nfe_product(product)
                for product in wizard.imported_products_ids
            ]
        if "product_id" in wizard._fields:
            product = wizard.product_id
            description = False
            if "nfse_service_description" in wizard._fields:
                description = wizard.nfse_service_description
            return [
                {
                    "name": description
                    or (product.display_name if product else _("Service")),
                    "product_id": product.id,
                    "quantity": 1.0,
                    "price_unit": wizard.amount_total or 0.0,
                    "uom_id": product.uom_po_id.id if product else False,
                }
            ]
        return []

    @api.model
    def _line_from_nfe_product(self, product):
        uom = product.uom_internal or product.product_id.uom_po_id
        return {
            "name": product.product_name
            or product.product_id.display_name
            or _("Item"),
            "product_id": product.product_id.id,
            "quantity": product.quantity_com or 0.0,
            "price_unit": product.price_unit_com or 0.0,
            "uom_id": uom.id,
        }

    def _apply_unique_order_line(self, order):
        """Copy the product and unit of the only purchase line.

        Fill keeps the XML description, quantity and price. The product
        and unit come from the order only when that order has one
        product line and the preview has one line. Several order lines
        stay unmatched here.
        """
        self.ensure_one()
        order_lines = order.order_line.filtered(
            lambda line: not line.display_type and line.product_id
        )
        if len(order_lines) != 1 or len(self.line_ids) != 1:
            return
        order_line = order_lines[0]
        preview = self.line_ids[0]
        preview.product_id = order_line.product_id
        preview.uom_id = order_line.product_uom or order_line.product_id.uom_po_id

    def _apply_service_allocation(self, order):
        """Preview the order service lines when they add up to the XML service.

        The NFS-e has one service and no quantity. When the draft already
        splits that service across several lines and the line amounts add
        up to the note, the preview keeps each order line: product,
        quantity and the unit price that preserves the line total.
        A different total leaves the single XML line in the preview.
        """
        self.ensure_one()
        order_lines = order.order_line.filtered(
            lambda line: not line.display_type and line.product_id
        ).sorted(key=lambda line: (line.sequence, line.id))
        if len(self.line_ids) != 1 or len(order_lines) < 2:
            return
        if any(line.product_id.type != "service" for line in order_lines):
            return
        if any(not line.product_qty for line in order_lines):
            return
        preview = self.line_ids[0]
        xml_amount = (preview.quantity or 0.0) * (preview.price_unit or 0.0)
        purchase_total = sum(order_lines.mapped("price_subtotal"))
        precision = order.currency_id.decimal_places or 2
        if float_compare(purchase_total, xml_amount, precision_digits=precision):
            return
        preview.unlink()
        for order_line in order_lines:
            quantity = order_line.product_qty
            self.env["l10n_br_fiscal_dfe.purchase.wizard.line"].create(
                {
                    "wizard_id": self.id,
                    "product_id": order_line.product_id.id,
                    "name": order_line.name or order_line.product_id.display_name,
                    "quantity": quantity,
                    "uom_id": (
                        order_line.product_uom or order_line.product_id.uom_po_id
                    ).id,
                    "price_unit": order_line.price_subtotal / quantity,
                }
            )

    def action_confirm(self):
        """Create one draft purchase order, or fill the open draft, and open it.

        A second confirmation reopens the order already linked to the
        document instead of creating another one. Filling an existing
        draft writes the preview lines and does not create a vendor bill.
        """
        self.ensure_one()
        if self.purchase_order_id:
            return self._fill_purchase_order()
        document = self.dfe_document_id
        orders = document._open_purchase_orders()
        if orders:
            return document._action_open_purchase_orders(orders)
        reason = document._get_purchase_block_reason()
        if reason:
            raise UserError(reason)
        cited = document._action_for_cited_purchase_orders()
        if cited:
            return cited
        self._check_preview_ready()
        order = self._create_purchase_order()
        return document._action_open_purchase_orders(order)

    def _check_preview_ready(self):
        self.ensure_one()
        if not self.partner_id:
            raise UserError(
                _("Match the supplier before generating the purchase order.")
            )
        if not self.line_ids:
            raise UserError(_("This document has no line to purchase."))
        missing = self.line_ids.filtered(lambda line: not line.product_id)
        if missing:
            raise UserError(
                _("Map a product for: %(names)s")
                % {"names": ", ".join(missing.mapped("name"))}
            )

    def _fill_purchase_order(self):
        """Write the preview onto the draft order and leave the bill uncreated."""
        self.ensure_one()
        order = self.purchase_order_id
        document = self.dfe_document_id
        if order.state not in ("draft", "sent"):
            raise UserError(
                _("Fill the purchase order from the DF-e while it is still a draft.")
            )
        if order.partner_id != self.partner_id:
            raise UserError(_("The DF-e supplier must match the purchase order."))
        reason = document.with_env(self.env)._get_dfe_link_block_reason(order)
        if reason and order.dfe_document_id != document:
            raise UserError(reason)
        self._check_preview_ready()
        order.order_line.unlink()
        order.write(
            {
                "fiscal_operation_id": self.fiscal_operation_id.id,
                "dfe_document_id": document.id,
                "partner_ref": document.document_number or document.access_key,
                "origin": document.access_key,
                "order_line": [
                    Command.create(
                        self._purchase_line_values(
                            line,
                            document.document_emission_date or fields.Datetime.now(),
                        )
                    )
                    for line in self.line_ids
                ],
            }
        )
        for order_line, wizard_line, taxes in zip(
            order.order_line,
            self.line_ids,
            self._purchase_line_taxes(),
            strict=True,
        ):
            order_line.write(
                {
                    "price_unit": wizard_line.price_unit,
                    "name": wizard_line.name,
                }
            )
            order_line._apply_dfe_fiscal_taxes(taxes)
        order._stamp_dfe_item_refs(document)
        return document._action_open_purchase_orders(order)

    def _create_purchase_order(self):
        self.ensure_one()
        document = self.dfe_document_id
        order = (
            self.env["purchase.order"]
            .with_company(self.company_id)
            .create(self._purchase_order_values())
        )
        for order_line, wizard_line, taxes in zip(
            order.order_line,
            self.line_ids,
            self._purchase_line_taxes(),
            strict=True,
        ):
            # The purchase compute replaces the XML price with the seller
            # price or the cost while the line is being created. Put the
            # XML price, description and taxes back once that compute has run.
            order_line.write(
                {
                    "price_unit": wizard_line.price_unit,
                    "name": wizard_line.name,
                }
            )
            order_line._apply_dfe_fiscal_taxes(taxes)
        order.origin = document.access_key
        order._stamp_dfe_item_refs(document)
        return order

    def _purchase_line_taxes(self):
        """Taxes of each preview line, from the fiscal document or the XML.

        A fiscal line already imported keeps the taxes written on it.
        Generating the order before that document exists reads the same
        rates from the complete XML. An empty set leaves the operation
        taxes in place.
        """
        self.ensure_one()
        fiscal_lines = self.dfe_document_id.fiscal_document_id.fiscal_line_ids
        fiscal_ready = bool(fiscal_lines) and len(fiscal_lines) == len(self.line_ids)
        parsed = (
            []
            if fiscal_ready and all(line.fiscal_tax_ids for line in fiscal_lines)
            else self._taxes_parsed_from_xml()
        )
        taxes = []
        for index, _line in enumerate(self.line_ids):
            fiscal_line = fiscal_lines[index] if fiscal_ready else False
            if fiscal_line and fiscal_line.fiscal_tax_ids:
                taxes.append(fiscal_line.fiscal_tax_ids)
            elif index < len(parsed):
                taxes.append(parsed[index])
            else:
                taxes.append(self.env["l10n_br_fiscal.tax"])
        return taxes

    def _taxes_parsed_from_xml(self):
        """One tax recordset per preview line, parsed from the complete XML."""
        self.ensure_one()
        try:
            wizard = self._import_wizard_from_document(self.dfe_document_id)
            parsed = wizard._dfe_purchase_line_taxes()
        except UserError:
            return []
        if len(parsed) == 1 and len(self.line_ids) > 1:
            return parsed * len(self.line_ids)
        if len(parsed) != len(self.line_ids):
            return []
        return parsed

    def _purchase_order_values(self):
        self.ensure_one()
        document = self.dfe_document_id
        ordered_on = document.document_emission_date or fields.Datetime.now()
        return {
            "partner_id": self.partner_id.id,
            "company_id": self.company_id.id,
            "currency_id": self.currency_id.id,
            "fiscal_operation_id": self.fiscal_operation_id.id,
            "dfe_document_id": document.id,
            "partner_ref": document.document_number or document.access_key,
            "origin": document.access_key,
            "date_order": ordered_on,
            "order_line": [
                Command.create(self._purchase_line_values(line, ordered_on))
                for line in self.line_ids
            ],
        }

    def _purchase_line_values(self, line, ordered_on):
        uom = line.uom_id or line.product_id.uom_po_id
        return {
            "product_id": line.product_id.id,
            "name": line.name or line.product_id.display_name,
            "product_qty": line.quantity,
            "price_unit": line.price_unit,
            "product_uom": uom.id,
            "fiscal_operation_id": self.fiscal_operation_id.id,
            "date_planned": ordered_on,
        }


class DfePurchaseWizardLine(models.TransientModel):
    _name = "l10n_br_fiscal_dfe.purchase.wizard.line"
    _description = "Purchase order line preview from a DF-e document"

    wizard_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.purchase.wizard",
        required=True,
        ondelete="cascade",
    )
    currency_id = fields.Many2one(related="wizard_id.currency_id")
    product_id = fields.Many2one(
        comodel_name="product.product",
        domain="[('purchase_ok', '=', True)]",
    )
    name = fields.Char(required=True)
    quantity = fields.Float(digits="Product Unit of Measure", default=1.0)
    uom_id = fields.Many2one(comodel_name="uom.uom", string="Unit of Measure")
    price_unit = fields.Monetary()

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if not self.product_id:
            return
        self.uom_id = self.uom_id or self.product_id.uom_po_id
        self.name = self.name or self.product_id.display_name
