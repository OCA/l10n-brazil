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
    dfe_access_key = fields.Char(
        related="dfe_document_id.access_key",
        string="DF-e Access Key",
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
    replace_order_lines = fields.Boolean(compute="_compute_replace_order_lines")

    @api.depends(
        "line_ids.product_id",
        "line_ids.purchase_line_id",
        "purchase_order_id",
        "purchase_order_id.order_line",
    )
    def _compute_replace_order_lines(self):
        for wizard in self:
            wizard.replace_order_lines = False

    @api.depends(
        "line_ids.product_id",
        "line_ids.name",
        "line_ids.purchase_line_id",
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
            elif wizard._matched_purchase_lines():
                wizard.warning = _(
                    "Confirming updates the matched purchase order lines "
                    "and keeps the other lines."
                )
            elif wizard.purchase_order_id.order_line:
                wizard.warning = _(
                    "Choose the purchase order line when the product is "
                    "not unique. Unmatched preview lines are added."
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
        preview.purchase_line_id = order_line

    def _apply_xped_order_lines(self, order):
        """Match preview lines whose XML already cites an order item."""
        self.ensure_one()
        refs = self.dfe_document_id._dfe_item_refs()
        used = self.line_ids.mapped("purchase_line_id")
        for preview, (xped, item) in zip(self.line_ids, refs, strict=False):
            if preview.purchase_line_id or not xped or not item:
                continue
            targets = (
                order._xped_purchase_lines(xped, item, self.dfe_document_id) - used
            )
            if len(targets) != 1:
                continue
            preview.purchase_line_id = targets
            preview.product_id = targets.product_id
            preview.uom_id = targets.product_uom or targets.product_id.uom_po_id
            used |= targets

    def _apply_unique_product_lines(self, order):
        """Match a preview line when its product is unique on both sides."""
        self.ensure_one()
        order_lines = self._product_order_lines(order)
        used = self.line_ids.mapped("purchase_line_id")
        for preview in self.line_ids.filtered(
            lambda line: not line.purchase_line_id and line.product_id
        ):
            same_preview = self.line_ids.filtered(
                lambda line, product=preview.product_id: line.product_id == product
            )
            same_order = (
                order_lines.filtered(
                    lambda line, product=preview.product_id: line.product_id == product
                )
                - used
            )
            if len(same_preview) != 1 or len(same_order) != 1:
                continue
            preview.purchase_line_id = same_order
            preview.uom_id = same_order.product_uom or same_order.product_id.uom_po_id
            used |= same_order

    def _create_allocation_preview_line(self, order_line):
        """Replace one preview slot with the purchase line it covers."""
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
                "purchase_line_id": order_line.id,
            }
        )

    def _apply_single_dfe_allocation(self, order):
        """Preview the order lines that cover the single XML line."""
        preview = self.line_ids[0]
        # An NFS-e preview can arrive without a product. The previous
        # service split still applies when the order service amounts add up.
        kind = order._dfe_line_kind(preview.product_id) or "service"
        used = self.line_ids.mapped("purchase_line_id")
        order_lines = order.order_line.filtered(
            lambda line: not line.display_type
            and line.product_id
            and order._dfe_line_kind(line.product_id) == kind
            and line not in used
        ).sorted(key=lambda line: (line.sequence, line.id))
        if len(order_lines) < 2:
            return
        if any(not line.product_qty for line in order_lines):
            return
        xml_amount = (preview.quantity or 0.0) * (preview.price_unit or 0.0)
        purchase_total = sum(order_lines.mapped("price_subtotal"))
        precision = order.currency_id.decimal_places or 2
        if float_compare(purchase_total, xml_amount, precision_digits=precision):
            return
        if kind == "goods" and not order._dfe_quantities_match(
            order_lines, preview.quantity
        ):
            return
        preview.unlink()
        for order_line in order_lines:
            self._create_allocation_preview_line(order_line)

    def _apply_goods_group_allocation(self, order):
        """Preview the purchase lines of each matching goods group."""
        if len(self.line_ids) < 2:
            return
        order_lines = order._dfe_open_lines_for_document(self.dfe_document_id).filtered(
            lambda line: order._dfe_line_kind(line.product_id) == "goods"
        )
        packed = order._dfe_goods_allocation_map(self.line_ids, order_lines)
        if not order._dfe_goods_groups_need_allocation(self.line_ids, packed):
            return
        self.line_ids.unlink()
        for order_line, _xml_line in packed:
            self._create_allocation_preview_line(order_line)

    def _apply_dfe_allocation(self, order):
        """Preview the order lines when they already cover the XML lines.

        One item stays on the existing split: service lines match on
        amount, goods lines also need the quantities to add up. Several
        goods lines follow the same rule, grouped by product, when each
        purchase line fits in one XML line. A different total or
        quantity leaves the XML lines in the preview.
        """
        self.ensure_one()
        if len(self.line_ids) == 1:
            self._apply_single_dfe_allocation(order)
            return
        self._apply_goods_group_allocation(order)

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
        """Write the preview onto the draft order and leave the bill uncreated.

        Matched lines are updated in place. Other lines of the draft stay.
        A preview line with no pair is added.
        """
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
        if reason and document not in order.dfe_document_ids:
            raise UserError(reason)
        self._check_preview_ready()
        self._apply_unique_product_lines(order)
        self._check_purchase_line_choices(order)
        if self._product_order_lines(order):
            filled = self._update_matched_purchase_lines(order, document)
        else:
            self._replace_purchase_lines(order, document)
            filled = order.order_line
        order._stamp_dfe_item_refs(document, filled)
        return order._dfe_reload_action()

    def _check_purchase_line_choices(self, order):
        """Refuse a purchase line that is not on this order or is used twice."""
        self.ensure_one()
        chosen = self.line_ids.mapped("purchase_line_id")
        if chosen - order.order_line:
            raise UserError(
                _("Each purchase order line on the preview must belong to this order.")
            )
        if len(chosen) != len(set(chosen.ids)):
            raise UserError(
                _("Each preview line must point at a different purchase order line.")
            )

    def _product_order_lines(self, order):
        return order.order_line.filtered(
            lambda line: not line.display_type and line.product_id
        ).sorted(key=lambda line: (line.sequence, line.id))

    def _matched_purchase_lines(self):
        """Purchase lines that the preview can update in place.

        One product line on each side is a match. Otherwise the preview
        updates the order lines it already points at, even when the note
        covers only part of the order.
        """
        self.ensure_one()
        order = self.purchase_order_id
        if not order:
            return self.env["purchase.order.line"]
        order_lines = self._product_order_lines(order)
        preview = self.line_ids
        if len(order_lines) == 1 and len(preview) == 1:
            return order_lines
        return preview.mapped("purchase_line_id")

    def _write_preview_on_purchase_line(
        self, order_line, wizard_line, taxes, ordered_on
    ):
        """Write the preview onto an existing line and keep its own data."""
        analytic = order_line.analytic_distribution
        discount = order_line.discount
        order_line.write(self._purchase_line_values(wizard_line, ordered_on))
        order_line.write(
            {
                "price_unit": wizard_line.price_unit,
                "name": wizard_line.name,
            }
        )
        order_line._apply_dfe_fiscal_taxes(taxes)
        restore = {}
        if analytic:
            restore["analytic_distribution"] = analytic
        if discount:
            restore["discount"] = discount
        if restore:
            order_line.write(restore)

    def _fill_order_values(self, order, document):
        """Header values of a fill. Keep a reference the order already has."""
        values = {
            "fiscal_operation_id": self.fiscal_operation_id.id,
            "dfe_document_ids": [Command.link(document.id)],
        }
        if not order.partner_ref:
            values["partner_ref"] = document.document_number or document.access_key
        if not order.origin:
            values["origin"] = document.access_key
        return values

    def _update_matched_purchase_lines(self, order, document):
        """Update the matched draft lines and add preview lines with no pair."""
        ordered_on = document.document_emission_date or fields.Datetime.now()
        order.write(self._fill_order_values(order, document))
        filled = self.env["purchase.order.line"]
        taxes = self._purchase_line_taxes()
        for wizard_line, tax in zip(self.line_ids, taxes, strict=True):
            order_line = wizard_line.purchase_line_id
            if not order_line and len(self.line_ids) == 1:
                order_lines = self._product_order_lines(order)
                if len(order_lines) == 1:
                    order_line = order_lines
            if order_line:
                self._write_preview_on_purchase_line(
                    order_line, wizard_line, tax, ordered_on
                )
                filled |= order_line
                continue
            created = self.env["purchase.order.line"].create(
                dict(
                    self._purchase_line_values(wizard_line, ordered_on),
                    order_id=order.id,
                )
            )
            created.write(
                {
                    "price_unit": wizard_line.price_unit,
                    "name": wizard_line.name,
                }
            )
            created._apply_dfe_fiscal_taxes(tax)
            filled |= created
        return filled

    def _replace_purchase_lines(self, order, document):
        """Replace every draft line with the preview."""
        order.order_line.unlink()
        order.write(
            {
                "fiscal_operation_id": self.fiscal_operation_id.id,
                "dfe_document_ids": [Command.link(document.id)],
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
        rates from the complete XML. When the preview keeps the purchase
        lines of a matching goods group, each line receives the taxes of
        the note line that covers it. An empty set leaves the operation
        taxes in place.
        """
        self.ensure_one()
        allocated = self._allocated_preview_taxes()
        if allocated:
            return allocated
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

    def _parsed_xml_taxes(self):
        """Tax recordsets of the note lines, in document order."""
        self.ensure_one()
        try:
            wizard = self._import_wizard_from_document(self.dfe_document_id)
            return wizard._dfe_purchase_line_taxes()
        except UserError:
            return []

    def _allocation_source_lines(self):
        """Note lines used to pack the purchase lines.

        The second value is true when those lines were created only for
        the tax mapping and must be removed afterwards.
        """
        fiscal_lines = self.dfe_document_id.fiscal_document_id.fiscal_line_ids
        if fiscal_lines:
            return fiscal_lines, False
        values = self._lines_from_fiscal_document(self.dfe_document_id)
        if not values:
            try:
                import_wizard = self._import_wizard_from_document(self.dfe_document_id)
            except UserError:
                return self.env["l10n_br_fiscal_dfe.purchase.wizard.line"], False
            values = self._lines_from_import_wizard(import_wizard)
        created = self.env["l10n_br_fiscal_dfe.purchase.wizard.line"]
        for line_values in values:
            created |= self.env["l10n_br_fiscal_dfe.purchase.wizard.line"].create(
                dict(line_values, wizard_id=self.id)
            )
        return created, True

    def _source_line_taxes(self, source_lines, ephemeral):
        """Taxes of each note line, from the fiscal document or the XML."""
        parsed = self._parsed_xml_taxes()
        taxes = []
        for index, line in enumerate(source_lines):
            if not ephemeral and line.fiscal_tax_ids:
                taxes.append(line.fiscal_tax_ids)
            elif index < len(parsed):
                taxes.append(parsed[index])
            else:
                return []
        return taxes

    def _allocated_preview_taxes(self):
        """Taxes of each kept purchase line, taken from the covering note line."""
        preview = self.line_ids
        order = self.purchase_order_id
        if (
            not order
            or len(preview) < 2
            or any(not line.purchase_line_id for line in preview)
        ):
            return []
        source_lines, ephemeral = self._allocation_source_lines()
        try:
            if not source_lines or len(source_lines) == len(preview):
                return []
            source_taxes = self._source_line_taxes(source_lines, ephemeral)
            if len(source_taxes) != len(source_lines):
                return []
            packed = order._dfe_goods_allocation_map(
                source_lines, preview.mapped("purchase_line_id")
            )
            if len(packed) != len(preview):
                return []
            taxes_by_purchase = {}
            index_by_source = {
                line.id: index for index, line in enumerate(source_lines)
            }
            for purchase_line, source_line in packed:
                taxes_by_purchase[purchase_line.id] = source_taxes[
                    index_by_source[source_line.id]
                ]
            return [taxes_by_purchase[line.purchase_line_id.id] for line in preview]
        finally:
            if ephemeral:
                source_lines.unlink()

    def _purchase_order_values(self):
        self.ensure_one()
        document = self.dfe_document_id
        ordered_on = document.document_emission_date or fields.Datetime.now()
        return {
            "partner_id": self.partner_id.id,
            "company_id": self.company_id.id,
            "currency_id": self.currency_id.id,
            "fiscal_operation_id": self.fiscal_operation_id.id,
            "dfe_document_ids": [Command.link(document.id)],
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
    allowed_purchase_line_ids = fields.Many2many(
        comodel_name="purchase.order.line",
        compute="_compute_allowed_purchase_line_ids",
    )
    purchase_line_id = fields.Many2one(
        comodel_name="purchase.order.line",
        string="Purchase Order Line",
        domain="[('id', 'in', allowed_purchase_line_ids)]",
    )

    @api.depends(
        "wizard_id.purchase_order_id",
        "wizard_id.purchase_order_id.order_line",
        "wizard_id.line_ids.purchase_line_id",
        "purchase_line_id",
    )
    def _compute_allowed_purchase_line_ids(self):
        for line in self:
            order = line.wizard_id.purchase_order_id
            if not order:
                line.allowed_purchase_line_ids = False
                continue
            used = (
                line.wizard_id.line_ids.mapped("purchase_line_id")
                - line.purchase_line_id
            )
            line.allowed_purchase_line_ids = order.order_line.filtered(
                lambda order_line, used=used: not order_line.display_type
                and order_line.product_id
                and order_line not in used
            )

    @api.onchange("product_id")
    def _onchange_product_id(self):
        if not self.product_id:
            return
        self.uom_id = self.uom_id or self.product_id.uom_po_id
        self.name = self.name or self.product_id.display_name
        order = self.wizard_id.purchase_order_id
        if order and not self.purchase_line_id:
            self.wizard_id._apply_unique_product_lines(order)
