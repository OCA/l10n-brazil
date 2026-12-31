# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

from lxml import etree
from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare
from odoo.tools.misc import formatLang


class DfeDocument(models.Model):
    _inherit = "l10n_br_fiscal_dfe.document"

    purchase_order_ids = fields.Many2many(
        comodel_name="purchase.order",
        relation="purchase_order_dfe_document_rel",
        column1="document_id",
        column2="order_id",
        string="Purchase Orders",
    )
    purchase_order_id = fields.Many2one(
        comodel_name="purchase.order",
        compute="_compute_purchase_order_id",
        string="Purchase Order",
    )
    purchase_block_reason = fields.Char(
        compute="_compute_purchase_block_reason",
        help="Why this document cannot generate a purchase order. "
        "Empty when generation can proceed.",
    )
    purchase_link_order_id = fields.Many2one(
        comodel_name="purchase.order",
        compute="_compute_purchase_link_order_id",
        string="Cited Purchase Order",
        help="Open purchase order of this supplier cited by a single xPed "
        "in the complete XML. Empty when none or several match.",
    )
    dfe_bill_block_reason = fields.Char(
        compute="_compute_dfe_bill_block_reason",
        help="Why this document cannot be imported as a vendor bill on a "
        "purchase order. Empty when the import can proceed.",
    )
    dfe_is_preselected = fields.Boolean(
        compute="_compute_dfe_bill_block_reason",
        help="True when this is the only document that can be imported "
        "on the purchase order currently open.",
    )
    dfe_show_import_bill = fields.Boolean(
        compute="_compute_dfe_bill_block_reason",
        help="True when the open purchase order is confirmed and this "
        "document can become its vendor bill.",
    )
    dfe_show_link = fields.Boolean(
        compute="_compute_dfe_bill_block_reason",
        help="True when this document can be linked to the purchase order "
        "currently open, without creating a vendor bill.",
    )
    dfe_show_fill = fields.Boolean(
        compute="_compute_dfe_bill_block_reason",
        help="True when the open purchase order is still a draft and this "
        "document can fill it, without creating a vendor bill.",
    )
    dfe_candidate_reason = fields.Char(
        compute="_compute_dfe_bill_block_reason",
        help="Bill block reason, or a warning when the DF-e amount differs "
        "from the purchase order currently open.",
    )
    dfe_show_unlink = fields.Boolean(
        compute="_compute_dfe_bill_block_reason",
        help="True when this document is linked to the open purchase order "
        "and that note has no vendor bill.",
    )
    dfe_filled = fields.Boolean(
        compute="_compute_dfe_bill_block_reason",
        help="True when a line of the open purchase order was filled from "
        "this document. A link alone does not set this mark.",
    )
    dfe_filled_label = fields.Char(
        compute="_compute_dfe_bill_block_reason",
        string="Filled",
        help="Filled when a line of the open purchase order was filled "
        "from this document. Empty when the note is only linked.",
    )
    utilization = fields.Selection(
        selection_add=[("linked", "Linked")],
        help="Available while the document is still authorized at the "
        "source and no purchase order or vendor bill is open. Linked "
        "while a purchase order is open. Posted while a vendor bill is "
        "posted. Empty when the source cancelled or denied the document.",
    )

    @api.depends("purchase_order_ids.state")
    def _compute_purchase_order_id(self):
        for record in self:
            record.purchase_order_id = record._open_purchase_orders()[:1]

    @api.depends(
        "document_state",
        "access_key",
        "company_id",
        "fiscal_document_id",
        "purchase_order_ids.state",
    )
    def _compute_purchase_block_reason(self):
        for record in self:
            record.purchase_block_reason = record._get_purchase_block_reason()

    @api.depends(
        "partner_id",
        "company_id",
        "dfe_ids.document_type_dfe",
        "dfe_ids.attachment_id",
        "purchase_order_ids.state",
        "purchase_order_ids.dfe_document_ids",
    )
    def _compute_purchase_link_order_id(self):
        for record in self:
            cited = record._purchase_orders_cited_by_xml()
            record.purchase_link_order_id = cited if len(cited) == 1 else False

    @api.depends("purchase_order_ids.state")
    def _compute_utilization(self):
        return super()._compute_utilization()

    @api.depends(
        "document_state",
        "access_key",
        "company_id",
        "document_amount",
        "fiscal_document_id",
        "purchase_order_ids.state",
        "purchase_order_ids.dfe_document_ids",
        "purchase_order_ids.order_line.dfe_document_id",
        "dfe_ids.document_type_dfe",
        "dfe_ids.attachment_id",
    )
    def _compute_dfe_bill_block_reason(self):
        order = self.env["purchase.order"].browse(
            self.env.context.get("dfe_purchase_order_id")
        )[:1]
        preselected_id = self.env.context.get("dfe_preselected_id") or False
        confirmed = self.env.context.get("dfe_purchase_order_state") in (
            "purchase",
            "done",
        )
        draft = self.env.context.get("dfe_purchase_order_state") in ("draft", "sent")
        for record in self:
            reason = record._get_dfe_bill_block_reason(order)
            link_reason = record._get_dfe_link_block_reason(order)
            record.dfe_bill_block_reason = reason
            record.dfe_is_preselected = bool(
                preselected_id and record.id == preselected_id and not reason
            )
            record.dfe_show_import_bill = confirmed and not reason
            already_linked = bool(order) and record in order.dfe_document_ids
            record.dfe_show_link = bool(order) and not link_reason
            record.dfe_show_fill = (
                bool(order)
                and draft
                and record._has_complete_xml()
                and (not link_reason or already_linked)
            )
            record.dfe_show_unlink = bool(
                already_linked
                and order.state != "cancel"
                and not order._dfe_open_vendor_bills(record)
            )
            record.dfe_filled = bool(
                order
                and order.order_line.filtered(
                    lambda line, document=record: line.dfe_document_id == document
                )
            )
            record.dfe_filled_label = _("Filled") if record.dfe_filled else False
            record.dfe_candidate_reason = reason or record._dfe_amount_mismatch_reason(
                order
            )

    def _get_dfe_bill_block_reason(self, order=None):
        """Return why this document cannot become a vendor bill of ``order``.

        A link to ``order`` itself is not a block: importing again reuses
        the bill. A link to another open purchase order is. Other notes
        of the same supplier can still be imported onto ``order``.
        """
        self.ensure_one()
        state = self.document_state
        if state == "3":
            return _("This document was cancelled at the source.")
        if state == "2":
            return _("This document was denied at the source.")
        if state and state != "1":
            return _("Only an authorized document can be imported.")
        if not self._has_complete_xml():
            return _("You can only import a vendor bill when the DF-e is completed.")
        document = self._same_company_fiscal_document()
        utilization_from_bills = getattr(document, "dfe_utilization_from_bills", None)
        if document and utilization_from_bills and utilization_from_bills() == "posted":
            return _("This document is already posted on a vendor bill.")
        if "manifestation_status" in self._fields and self.manifestation_status in (
            "desconhecido",
            "nao_realizado",
        ):
            return _(
                "This document cannot be imported because the recipient rejected it."
            )
        orders = self._open_purchase_orders()
        if order:
            orders = orders - order
        if orders:
            return _("This document is already linked to %(order)s.") % {
                "order": orders[:1].display_name
            }
        return False

    def _get_dfe_link_block_reason(self, order=None):
        """Return why this document cannot be linked to ``order``.

        Linking does not need the complete XML. A document already linked
        to ``order`` is not offered again. A link to another open order is
        a block.
        """
        self.ensure_one()
        if not order:
            return _("Open the purchase order to link this DF-e.")
        if order.state == "cancel":
            return _("A cancelled purchase order cannot be linked to a DF-e.")
        if self in order.dfe_document_ids:
            return _("This document is already linked to this purchase order.")
        state = self.document_state
        if state == "3":
            return _("This document was cancelled at the source.")
        if state == "2":
            return _("This document was denied at the source.")
        if state and state != "1":
            return _("Only an authorized document can be linked.")
        document = self._same_company_fiscal_document()
        utilization_from_bills = getattr(document, "dfe_utilization_from_bills", None)
        if document and utilization_from_bills and utilization_from_bills() == "posted":
            return _("This document is already posted on a vendor bill.")
        if "manifestation_status" in self._fields and self.manifestation_status in (
            "desconhecido",
            "nao_realizado",
        ):
            return _(
                "This document cannot be linked because the recipient rejected it."
            )
        orders = self._open_purchase_orders() - order
        if orders:
            return _("This document is already linked to %(order)s.") % {
                "order": orders[:1].display_name
            }
        return False

    def _dfe_amount_mismatch_reason(self, order):
        """Warn when this document total differs from the open purchase order.

        A note that covers only some lines is compared with those lines
        when each product is unique on both sides. A different total
        against the whole order is then expected.
        """
        self.ensure_one()
        if not order:
            return False
        currency = order.currency_id or self.currency_id or order.company_id.currency_id
        precision = currency.decimal_places if currency else 2
        amount = self.document_amount or 0.0
        if not float_compare(
            amount,
            order.amount_total or 0.0,
            precision_digits=precision,
        ):
            return False
        matched = order._dfe_unique_product_lines(self)
        if matched and not float_compare(
            amount,
            sum(matched.mapped("price_subtotal")),
            precision_digits=precision,
        ):
            return False
        return _("The DF-e amount differs from the purchase order.")

    def action_preview_pdf_for_purchase(self):
        """Open this document PDF from the purchase candidate list."""
        self.ensure_one()
        order = self.env["purchase.order"].browse(
            self.env.context.get("purchase_order_id")
        )
        if order:
            return order._preview_dfe_pdf(self)
        return self.make_pdf()

    def action_link_dfe_for_purchase(self):
        """Link this document to the purchase order currently open."""
        self.ensure_one()
        order = self.env["purchase.order"].browse(
            self.env.context.get("purchase_order_id")
        )
        if not order:
            raise UserError(_("Open the purchase order to link this DF-e."))
        order.action_link_dfe(self)
        return order._dfe_reload_action()

    def action_unlink_dfe_for_purchase(self):
        """Unlink this document from the purchase order currently open."""
        self.ensure_one()
        order = self.env["purchase.order"].browse(
            self.env.context.get("purchase_order_id")
        )
        if not order:
            raise UserError(_("Open the purchase order to unlink this DF-e."))
        order.action_unlink_dfe(self)
        return order._dfe_reload_action()

    def action_fill_purchase_order_from_dfe(self):
        """Open the preview that fills the open draft purchase order."""
        self.ensure_one()
        order = self.env["purchase.order"].browse(
            self.env.context.get("purchase_order_id")
        )
        if not order:
            raise UserError(_("Open the purchase order to fill it from this DF-e."))
        return order.action_fill_dfe(self)

    def action_import_vendor_bill_for_purchase(self):
        """Import this document as the vendor bill of the purchase order."""
        self.ensure_one()
        order = self.env["purchase.order"].browse(
            self.env.context.get("purchase_order_id")
        )
        if not order:
            raise UserError(_("Open the purchase order to import this vendor bill."))
        return order.action_import_dfe_bill(self)

    def _open_purchase_orders(self):
        """Purchase orders generated from this document that are still in use."""
        self.ensure_one()
        return self.purchase_order_ids.filtered(lambda order: order.state != "cancel")

    def write(self, vals):
        """Alert open purchase orders when the source cancels the document.

        A posted vendor bill already receives its own alert. This note
        covers a document that is only linked to a purchase order. The
        order and its vendor bill stay unchanged.
        """
        old_states = (
            {record.id: record.document_state for record in self}
            if "document_state" in vals
            else {}
        )
        result = super().write(vals)
        if vals.get("document_state") == "3":
            for record in self.filtered(lambda item: old_states.get(item.id) != "3"):
                record._alert_linked_orders_cancelled_at_source()
        return result

    def _posted_vendor_bill_exists(self):
        """Whether accounting already reports a posted vendor bill."""
        self.ensure_one()
        document = self._same_company_fiscal_document()
        utilization_from_bills = getattr(document, "dfe_utilization_from_bills", None)
        return bool(
            document and utilization_from_bills and utilization_from_bills() == "posted"
        )

    def _alert_linked_orders_cancelled_at_source(self):
        """Notify each open purchase order once about the source cancellation."""
        self.ensure_one()
        if self._posted_vendor_bill_exists():
            return
        for order in self._open_purchase_orders():
            order._schedule_dfe_source_cancel_alert(self)

    def _dfe_distribution_source(self):
        """Authority and fiscal type shown on the cancellation alert."""
        self.ensure_one()
        labels = dict(self._fields["fiscal_type"]._description_selection(self.env))
        fiscal_type = labels.get(self.fiscal_type, self.fiscal_type or "")
        authority = "ADN" if self.fiscal_type == "nfse" else "SEFAZ"
        if fiscal_type:
            return f"{authority} ({fiscal_type})"
        return authority

    def _linked_order_vendor_bills(self, order):
        """Draft or posted vendor bills already created from this order."""
        self.ensure_one()
        return order.invoice_ids.filtered(lambda move: move.state != "cancel")

    def _linked_order_source_cancel_message(self, order):
        """Explain which linked document the source cancelled."""
        self.ensure_one()
        supplier = self.partner_id.display_name or self.emitter or _("Unknown supplier")
        amount = formatLang(
            self.env,
            self.document_amount or 0.0,
            currency_obj=self.currency_id,
        )
        bills = self._linked_order_vendor_bills(order)
        bill_label = (
            ", ".join(bill.display_name for bill in bills) if bills else _("None")
        )
        return Markup(
            "<p>%(title)s</p>"
            "<p>Access key: %(key)s</p>"
            "<p>Supplier: %(supplier)s</p>"
            "<p>Amount: %(amount)s</p>"
            "<p>Purchase order: %(order)s</p>"
            "<p>Vendor bill: %(bill)s</p>"
            "<p>Source: %(source)s</p>"
        ) % {
            "title": _(
                "The fiscal document linked to this purchase order "
                "was cancelled at the source."
            ),
            "key": self.access_key or "",
            "supplier": supplier,
            "amount": amount,
            "order": order.display_name,
            "bill": bill_label,
            "source": self._dfe_distribution_source(),
        }

    def _get_purchase_block_reason(self):
        """Return why this inbox document cannot generate a purchase order.

        A cancelled or denied source, a posted vendor bill and a blocking
        manifestation stop the action. A draft bill does not: the purchase
        order is created from that bill.
        """
        self.ensure_one()
        state = self.document_state
        if state == "3":
            return _("This document was cancelled at the source.")
        if state == "2":
            return _("This document was denied at the source.")
        if state and state != "1":
            return _("Only an authorized document can generate a purchase order.")
        if self._has_complete_xml() and state != "1":
            return _("Only an authorized document can generate a purchase order.")
        document = self._same_company_fiscal_document()
        utilization_from_bills = getattr(document, "dfe_utilization_from_bills", None)
        if document and utilization_from_bills and utilization_from_bills() == "posted":
            return _("This document is already posted on a vendor bill.")
        if "manifestation_status" in self._fields and self.manifestation_status in (
            "desconhecido",
            "nao_realizado",
        ):
            return _(
                "This document cannot generate a purchase order because "
                "the recipient rejected it."
            )
        return False

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        """Show the purchase block on the monitor lists.

        The NF-e and NFS-e monitors use their own lists. Those lists are
        not extensions of the generic one, so the reason added there would
        stay on the generic list only.
        """
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type != "list" or arch.xpath("//field[@name='purchase_block_reason']"):
            return arch, view
        anchors = arch.xpath("//field[@name='import_block_reason']")
        if anchors:
            anchors[-1].addnext(
                etree.fromstring(
                    '<field name="purchase_block_reason" optional="show" '
                    'groups="purchase.group_purchase_user"/>'
                )
            )
        return arch, view

    def _get_utilization(self):
        utilization = super()._get_utilization()
        if not utilization or utilization == "posted":
            return utilization
        if self._open_purchase_orders():
            return "linked"
        return utilization

    def _action_open_purchase_orders(self, orders):
        action = self.env["ir.actions.act_window"]._for_xml_id("purchase.purchase_rfq")
        if len(orders) == 1:
            action.update(
                {
                    "view_mode": "form",
                    "res_id": orders.id,
                    "views": [(False, "form")],
                }
            )
        else:
            action["domain"] = [("id", "in", orders.ids)]
        return action

    def _xped_values(self):
        """Buyer order references (``xPed``) in the complete XML.

        A local-name lookup keeps this module independent of the NF-e
        parser. An NFS-e without that tag, or a file that is not XML,
        returns nothing and the usual purchase order is created.
        """
        self.ensure_one()
        complete = self.dfe_ids.filtered(
            lambda item: item.document_type_dfe == "complete"
        )[:1]
        attachment = complete.attachment_id
        if not attachment:
            return []
        raw = attachment.with_context(bin_size=False).datas
        if not raw:
            return []
        try:
            root = etree.fromstring(base64.b64decode(raw))
        except (etree.XMLSyntaxError, ValueError):
            return []
        values = []
        for node in root.xpath("//*[local-name()='xPed']"):
            text = (node.text or "").strip()
            if text and text not in values:
                values.append(text)
        return values

    def _dfe_preview_products(self):
        """Products already mapped on the fiscal document, when it exists."""
        self.ensure_one()
        fiscal = self.fiscal_document_id
        if fiscal and fiscal.fiscal_line_ids:
            return fiscal.fiscal_line_ids.mapped("product_id")
        return self.env["product.product"]

    def _dfe_item_refs(self):
        """``xPed`` and item of each complete XML line, in document order.

        An NF-e keeps those tags on each product. An NFS-e has at most one
        pair, under the service complement. A missing tag stays empty so
        the generated purchase line can receive the order name and the
        item position instead.
        """
        self.ensure_one()
        complete = self.dfe_ids.filtered(
            lambda item: item.document_type_dfe == "complete"
        )[:1]
        attachment = complete.attachment_id
        if not attachment:
            return []
        raw = attachment.with_context(bin_size=False).datas
        if not raw:
            return []
        try:
            root = etree.fromstring(base64.b64decode(raw))
        except (etree.XMLSyntaxError, ValueError):
            return []
        items = root.xpath("//*[local-name()='det']")
        if items:
            refs = []
            for item in items:
                refs.append(self._xml_item_ref(item))
            return refs
        complement = root.xpath("//*[local-name()='infoCompl']")[:1]
        if complement:
            return [self._xml_item_ref(complement[0])]
        return []

    @staticmethod
    def _xml_child_text(node, name):
        found = node.xpath(f".//*[local-name()='{name}']")[:1]
        if not found:
            return ""
        return (found[0].text or "").strip()

    def _xml_item_ref(self, node):
        item = self._xml_child_text(node, "nItemPed") or self._xml_child_text(
            node, "xItemPed"
        )
        return self._xml_child_text(node, "xPed"), item

    def _purchase_orders_cited_by_xml(self):
        """Open orders of this supplier cited by ``xPed``.

        The same three keys used to match a bill line apply here: the
        order name, the vendor reference and the line partner order.
        A cancelled order is left out. An order already linked to another
        inbox document stays, because one order can hold several notes.
        """
        self.ensure_one()
        refs = self._xped_values()
        if not refs or not self.partner_id:
            return self.env["purchase.order"]
        ref_domain = ["|", ("name", "in", refs), ("partner_ref", "in", refs)]
        if "partner_order" in self.env["purchase.order.line"]._fields:
            ref_domain = ["|", ("order_line.partner_order", "in", refs), *ref_domain]
        orders = self.env["purchase.order"].search(
            [
                ("company_id", "=", self.company_id.id),
                ("partner_id", "=", self.partner_id.id),
                ("state", "!=", "cancel"),
                *ref_domain,
            ]
        )
        return orders

    def _link_cited_purchase_order(self, order):
        """Attach this document to ``order`` and open it.

        Linking does not import the vendor bill. That stays on the
        confirmed purchase order.
        """
        self.ensure_one()
        order.ensure_one()
        order._link_dfe_document(self)
        return self._action_open_purchase_orders(order)

    def _action_choose_cited_purchase_order(self, orders):
        """Open the cited orders so the user can link one of them."""
        self.ensure_one()
        view = self.env.ref("l10n_br_purchase_dfe.purchase_order_dfe_link_list")
        return {
            "name": _("Link Purchase Order"),
            "type": "ir.actions.act_window",
            "res_model": "purchase.order",
            "view_mode": "list",
            "views": [(view.id, "list")],
            "domain": [("id", "in", orders.ids)],
            "target": "current",
            "context": {"link_dfe_document_id": self.id},
        }

    def _action_for_cited_purchase_orders(self):
        """Link one cited order, or ask when several match.

        Returns False when the XML does not cite an open order, so the
        caller creates a purchase order as usual.
        """
        self.ensure_one()
        cited = self._purchase_orders_cited_by_xml()
        if len(cited) == 1:
            return self._link_cited_purchase_order(cited)
        if len(cited) > 1:
            return self._action_choose_cited_purchase_order(cited)
        return False

    def action_generate_purchase_order(self):
        """Open the import wizard, or the purchase order already generated.

        The wizard is the same one that imports the fiscal document and the
        vendor bill. Import Purchase Order creates the three records. A
        second call reopens the order that is still in use. An ``xPed``
        that cites one open order of this supplier links that order
        instead of creating another.
        """
        self.ensure_one()
        orders = self._open_purchase_orders()
        if orders:
            return self._action_open_purchase_orders(orders)
        reason = self._get_purchase_block_reason()
        if reason:
            raise UserError(reason)
        complete = self.dfe_ids.filtered(
            lambda item: item.document_type_dfe == "complete"
        )[:1]
        if not complete or not complete.attachment_id:
            raise UserError(
                _(
                    "You can only generate a purchase order when the "
                    "DF-e is completed."
                )
            )
        cited = self._action_for_cited_purchase_orders()
        if cited:
            return cited
        context = {
            "default_file": complete.attachment_id.with_context(bin_size=False).datas,
            "default_company_id": self.company_id.id,
        }
        company = self.company_id
        if (
            "nfse_import_product_id" in company._fields
            and company.nfse_import_product_id
        ):
            context["default_product_id"] = company.nfse_import_product_id.id
        return {
            "name": _("Import XML"),
            "type": "ir.actions.act_window",
            "res_model": "l10n_br_fiscal.document.import.wizard",
            "view_mode": "form",
            "target": "new",
            "context": context,
        }
