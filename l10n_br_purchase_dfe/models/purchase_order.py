# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import re

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import float_compare


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    dfe_document_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal_dfe.document",
        relation="purchase_order_dfe_document_rel",
        column1="order_id",
        column2="document_id",
        string="Linked DF-e Documents",
        copy=False,
        help="Inbox documents linked to this order. One order can hold "
        "several notes from the same supplier.",
    )
    dfe_document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.document",
        string="DF-e Document",
        compute="_compute_dfe_document_id",
        inverse="_inverse_dfe_document_id",
        store=True,
        index=True,
        help="First inbox document linked to this order. Kept so a single "
        "link still reads as one document.",
    )
    dfe_linked_count = fields.Integer(
        compute="_compute_dfe_linked_count",
        string="Linked DF-e Count",
    )
    dfe_candidate_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal_dfe.document",
        compute="_compute_dfe_candidates",
        string="DF-e Documents",
    )
    dfe_preselected_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.document",
        compute="_compute_dfe_candidates",
        string="Preselected DF-e",
    )
    dfe_candidate_count = fields.Integer(
        compute="_compute_dfe_candidates",
        string="DF-e Count",
    )
    dfe_eligible_count = fields.Integer(
        compute="_compute_dfe_candidates",
        string="Eligible DF-e Count",
    )
    dfe_preselected_type = fields.Char(
        compute="_compute_dfe_candidates",
        string="DF-e Type",
    )
    dfe_preselected_serie = fields.Char(
        compute="_compute_dfe_candidates",
        string="DF-e Series",
    )
    dfe_preselected_number = fields.Char(
        compute="_compute_dfe_candidates",
        string="DF-e Number",
    )
    dfe_preselected_date = fields.Datetime(
        compute="_compute_dfe_candidates",
        string="DF-e Date",
    )
    dfe_preselected_currency_id = fields.Many2one(
        comodel_name="res.currency",
        compute="_compute_dfe_candidates",
    )
    dfe_preselected_amount = fields.Monetary(
        compute="_compute_dfe_candidates",
        string="DF-e Amount",
        currency_field="dfe_preselected_currency_id",
    )
    dfe_show_link = fields.Boolean(
        compute="_compute_dfe_candidates",
        help="True when the only eligible DF-e can be linked to this order.",
    )
    dfe_show_fill = fields.Boolean(
        compute="_compute_dfe_candidates",
        help="True when this draft order can be filled from the only eligible DF-e.",
    )
    dfe_show_fill_linked = fields.Boolean(
        compute="_compute_dfe_candidates",
        help="True when this draft order can be filled from the only linked "
        "DF-e and the unique-document banner is not already showing Fill.",
    )
    dfe_banner_filled = fields.Boolean(
        compute="_compute_dfe_candidates",
        help="True when a line of this order was filled from the DF-e that "
        "the form banner would fill.",
    )
    dfe_line_warning = fields.Text(
        readonly=True,
        help="Vendor bill lines left without a matching purchase line.",
    )
    dfe_access_key = fields.Char(
        related="dfe_document_id.access_key",
        string="DF-e Access Key",
    )
    dfe_document_display = fields.Char(
        compute="_compute_dfe_document_display",
        string="Linked DF-e",
    )
    dfe_show_unlink = fields.Boolean(
        compute="_compute_dfe_candidates",
        help="True when this order is linked to a DF-e and has no vendor bill.",
    )
    dfe_show_import_all = fields.Boolean(
        compute="_compute_dfe_candidates",
        help="True when this confirmed order can import DF-e notes from the "
        "banner. Linked notes are imported first. With none linked, every "
        "ready note of the supplier is imported, each as its own vendor bill.",
    )

    @api.depends("dfe_document_ids")
    def _compute_dfe_document_id(self):
        for order in self:
            order.dfe_document_id = order.dfe_document_ids[:1]

    @api.depends("dfe_document_ids")
    def _compute_dfe_linked_count(self):
        for order in self:
            order.dfe_linked_count = len(order.dfe_document_ids)

    def _inverse_dfe_document_id(self):
        """Keep writes of the first document on the many-to-many link."""
        for order in self:
            document = order.dfe_document_id
            if document:
                order.dfe_document_ids = [Command.link(document.id)]
            else:
                order.dfe_document_ids = [Command.clear()]

    @api.depends(
        "dfe_document_ids",
        "dfe_document_ids.document_number",
        "dfe_document_ids.fiscal_type",
    )
    def _compute_dfe_document_display(self):
        for order in self:
            labels = dict(
                self.env["l10n_br_fiscal_dfe.document"]
                ._fields["fiscal_type"]
                ._description_selection(order.env)
            )
            parts = []
            for document in order.dfe_document_ids:
                fiscal_type = (
                    labels.get(document.fiscal_type) or document.fiscal_type or ""
                )
                number = document.document_number or ""
                label = " ".join(part for part in (fiscal_type, number) if part)
                if label:
                    parts.append(label)
            order.dfe_document_display = ", ".join(parts) or False

    @api.depends(
        "partner_id",
        "company_id",
        "state",
        "dfe_document_ids",
        "invoice_ids.state",
        "invoice_status",
        "order_line.dfe_document_id",
    )
    def _compute_dfe_candidates(self):
        for order in self:
            documents = order._supplier_dfe_documents()
            # The bill block depends on which order is on screen. A link to
            # this order is not a block, so the same bill can be imported
            # again. Another note of this supplier stays eligible.
            documents.invalidate_recordset(
                [
                    "dfe_bill_block_reason",
                    "dfe_is_preselected",
                    "dfe_show_import_bill",
                    "dfe_show_link",
                    "dfe_show_fill",
                    "dfe_candidate_reason",
                ]
            )
            contextual = documents.with_context(
                dfe_purchase_order_id=order.id,
                dfe_purchase_order_state=order.state,
            )
            contextual.mapped("dfe_bill_block_reason")
            order.dfe_candidate_ids = documents
            eligible = contextual.filtered(
                lambda document: not document.dfe_bill_block_reason
            )
            preselected = eligible if len(eligible) == 1 else False
            order.dfe_preselected_id = preselected
            order.dfe_candidate_count = len(documents)
            order.dfe_eligible_count = len(eligible)
            order.dfe_preselected_type = False
            order.dfe_preselected_serie = False
            order.dfe_preselected_number = False
            order.dfe_preselected_date = False
            order.dfe_preselected_amount = 0.0
            order.dfe_preselected_currency_id = order.currency_id
            order.dfe_show_link = False
            order.dfe_show_fill = False
            order.dfe_show_fill_linked = False
            order.dfe_banner_filled = False
            order.dfe_show_import_all = order._dfe_show_banner_import(eligible)
            order.dfe_show_unlink = bool(
                order.dfe_linked_count == 1
                and order.state != "cancel"
                and order.invoice_status != "invoiced"
                and not order._dfe_open_vendor_bills(order.dfe_document_ids)
            )
            if preselected:
                labels = dict(
                    preselected._fields["fiscal_type"]._description_selection(order.env)
                )
                order.dfe_preselected_type = labels.get(preselected.fiscal_type)
                order.dfe_preselected_serie = preselected.serie
                order.dfe_preselected_number = preselected.document_number
                order.dfe_preselected_date = preselected.document_emission_date
                order.dfe_preselected_amount = preselected.document_amount
                order.dfe_preselected_currency_id = (
                    preselected.currency_id or order.currency_id
                )
                link_reason = preselected._get_dfe_link_block_reason(order)
                already_linked = preselected in order.dfe_document_ids
                order.dfe_show_link = not link_reason
                order.dfe_show_fill = (
                    order.state in ("draft", "sent")
                    and preselected._has_complete_xml()
                    and (not link_reason or already_linked)
                )
            linked = (
                order.dfe_document_ids[:1] if order.dfe_linked_count == 1 else False
            )
            order.dfe_show_fill_linked = bool(
                not order.dfe_show_fill
                and linked
                and order.state in ("draft", "sent")
                and linked._has_complete_xml()
            )
            fill_document = False
            if order.dfe_show_fill:
                fill_document = preselected
            elif order.dfe_show_fill_linked:
                fill_document = linked
            order.dfe_banner_filled = bool(
                fill_document
                and order.order_line.filtered(
                    lambda line, document=fill_document: line.dfe_document_id
                    == document
                )
            )

    def _supplier_digits(self):
        self.ensure_one()
        partner = self.partner_id
        if not partner:
            return ""
        if "cnpj_cpf_stripped" in partner._fields and partner.cnpj_cpf_stripped:
            return partner.cnpj_cpf_stripped
        return re.sub(r"\D", "", partner.vat or "")

    def _supplier_dfe_documents(self):
        """Inbox documents of this order's supplier and company.

        The partner on the inbox is enough. An NFS-e whose partner is still
        empty is included when its VAT digits are the supplier CNPJ.
        """
        self.ensure_one()
        documents = self.env["l10n_br_fiscal_dfe.document"]
        if not self.partner_id:
            return documents
        documents = documents.search(
            [
                ("company_id", "=", self.company_id.id),
                ("partner_id", "=", self.partner_id.id),
            ]
        )
        digits = self._supplier_digits()
        if not digits:
            return documents
        unmatched = documents.search(
            [
                ("company_id", "=", self.company_id.id),
                ("partner_id", "=", False),
                ("vat", "!=", False),
            ]
        )
        return documents | unmatched.filtered(
            lambda document, digits=digits: re.sub(r"\D", "", document.vat or "")
            == digits
        )

    def action_link_dfe_document(self):
        """Link the inbox document from the xPed choice list to this order."""
        self.ensure_one()
        document = self.env["l10n_br_fiscal_dfe.document"].browse(
            self.env.context.get("link_dfe_document_id")
        )
        if not document:
            raise UserError(_("Open the DF-e document to link this purchase order."))
        if self not in document._purchase_orders_cited_by_xml():
            raise UserError(_("This purchase order is not referenced by the DF-e."))
        return document._link_cited_purchase_order(self)

    def action_link_dfe(self, document):
        """Attach an inbox document to this order and leave the lines unchanged.

        The buyer chooses the document on the order. ``xPed`` is not
        required. Linking does not create a vendor bill.
        """
        self.ensure_one()
        document.ensure_one()
        if self.state == "cancel":
            raise UserError(_("A cancelled purchase order cannot be linked to a DF-e."))
        if document not in self._supplier_dfe_documents():
            raise UserError(
                _("This DF-e does not belong to the supplier of this purchase order.")
            )
        reason = document.with_env(self.env)._get_dfe_link_block_reason(self)
        if reason:
            raise UserError(reason)
        self._link_dfe_document(document)
        return True

    def _link_dfe_document(self, document):
        """Add ``document`` to the notes already linked to this order."""
        self.ensure_one()
        document.ensure_one()
        self.dfe_document_ids = [Command.link(document.id)]

    def _dfe_open_vendor_bills(self, documents=None):
        """Vendor bills of this order that are not cancelled.

        ``invoice_ids`` only sees bills whose lines point at a purchase
        line. An imported DF-e bill can stay unlinked when the products
        do not match, so the origin and the DF-e key are checked too.
        When ``documents`` is one note of several, only that note's bill
        is returned.
        """
        self.ensure_one()
        documents = documents if documents is not None else self.dfe_document_ids
        bills = self.env["account.move"]
        move_fields = self.env["account.move"]._fields
        if "fiscal_document_id" in move_fields:
            for document in documents:
                if not document.access_key:
                    continue
                bills |= self.env["account.move"].search(
                    [
                        ("move_type", "in", ("in_invoice", "in_refund")),
                        ("state", "!=", "cancel"),
                        ("company_id", "=", self.company_id.id),
                        (
                            "fiscal_document_id.document_key",
                            "=",
                            document.access_key,
                        ),
                    ]
                )
        if documents and documents != self.dfe_document_ids:
            return bills
        bills |= self.invoice_ids.filtered(lambda move: move.state != "cancel")
        if self.name:
            bills |= self.env["account.move"].search(
                [
                    ("move_type", "in", ("in_invoice", "in_refund")),
                    ("invoice_origin", "=", self.name),
                    ("state", "!=", "cancel"),
                    ("company_id", "=", self.company_id.id),
                ]
            )
        return bills

    def action_unlink_dfe(self, document=None):
        """Detach one linked DF-e and leave the purchase lines unchanged.

        A vendor bill keeps that document on the order. Cancel that bill
        before unlinking. Unlinking does not change utilization of a
        document that is still posted. The banner unlinks only when one
        note is linked; the candidate list names the note.
        """
        self.ensure_one()
        documents = self.dfe_document_ids
        if document:
            document.ensure_one()
            if document not in documents:
                raise UserError(_("This purchase order is not linked to a DF-e."))
            documents = document
        elif not documents:
            raise UserError(_("This purchase order is not linked to a DF-e."))
        elif len(documents) > 1:
            raise UserError(_("Choose the DF-e to unlink from this purchase order."))
        if self.state == "cancel":
            raise UserError(_("A cancelled purchase order cannot unlink a DF-e."))
        if self._dfe_open_vendor_bills(documents):
            raise UserError(_("Cancel the vendor bill before unlinking the DF-e."))
        self.dfe_document_ids = [Command.unlink(documents.id)]
        return True

    def action_link_preselected_dfe(self):
        """Link the only eligible inbox document of this order."""
        self.ensure_one()
        if not self.dfe_preselected_id:
            raise UserError(_("Choose a DF-e document to link to this purchase order."))
        return self.action_link_dfe(self.dfe_preselected_id)

    def action_fill_dfe(self, document):
        """Open the preview that fills this draft order from the DF-e.

        Confirming the preview writes the XML lines. It does not create
        a vendor bill.
        """
        self.ensure_one()
        document.ensure_one()
        if self.state not in ("draft", "sent"):
            raise UserError(
                _("Fill the purchase order from the DF-e while it is still a draft.")
            )
        if document not in self._supplier_dfe_documents():
            raise UserError(
                _("This DF-e does not belong to the supplier of this purchase order.")
            )
        reason = document.with_env(self.env)._get_dfe_link_block_reason(self)
        if reason and document not in self.dfe_document_ids:
            raise UserError(reason)
        if not document._has_complete_xml():
            raise UserError(
                _("You can only fill a purchase order when the DF-e is completed.")
            )
        values = self.env["l10n_br_fiscal_dfe.purchase.wizard"]._values_from_document(
            document
        )
        values["purchase_order_id"] = self.id
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(values)
        wizard._apply_unique_order_line(self)
        wizard._apply_xped_order_lines(self)
        wizard._apply_unique_product_lines(self)
        wizard._apply_dfe_allocation(self)
        return {
            "name": _("Fill Purchase Order"),
            "type": "ir.actions.act_window",
            "res_model": "l10n_br_fiscal_dfe.purchase.wizard",
            "view_mode": "form",
            "res_id": wizard.id,
            "target": "new",
        }

    def action_fill_preselected_dfe(self):
        """Fill this draft order from the only eligible inbox document."""
        self.ensure_one()
        if not self.dfe_preselected_id:
            raise UserError(_("Choose a DF-e document to fill this purchase order."))
        return self.action_fill_dfe(self.dfe_preselected_id)

    def action_fill_linked_dfe(self):
        """Fill this draft order from the only linked inbox document."""
        self.ensure_one()
        if len(self.dfe_document_ids) != 1:
            raise UserError(_("Choose a DF-e document to fill this purchase order."))
        return self.action_fill_dfe(self.dfe_document_ids)

    def action_import_dfe_bill(self, document):
        """Import the vendor bill of an inbox document onto this order.

        The purchase order must already be confirmed. The bill comes from
        the XML. Lines are linked only when the target is unique.
        """
        move = self._import_dfe_bill(document)
        return self._dfe_import_notification(move)

    def action_import_eligible_dfe_bills(self):
        """Import the banner DF-e notes, one vendor bill each.

        Linked notes win. With none linked, every ready note of this
        supplier is imported.
        """
        self.ensure_one()
        documents = self._dfe_banner_import_documents()
        if self.dfe_document_ids:
            if not documents:
                raise UserError(_("Choose a DF-e document to import the vendor bill."))
        elif len(documents) < 2:
            raise UserError(_("Choose a DF-e document to import the vendor bill."))
        moves = self.env["account.move"]
        for document in documents:
            moves |= self._import_dfe_bill(document)
        return self._dfe_import_notification(moves)

    def _dfe_show_banner_import(self, eligible):
        """True when the multi-note banner should offer Import DF-e."""
        self.ensure_one()
        if self.state not in ("purchase", "done"):
            return False
        if self.dfe_document_ids:
            return bool(self._dfe_linked_notes_ready_to_import()) and len(eligible) > 1
        return len(self._dfe_notes_without_bill(eligible)) > 1

    def _dfe_banner_import_documents(self):
        """Notes the banner Import DF-e should bill.

        A linked note is the import target. Other eligible notes of the
        same supplier stay on the DF-e list. With none linked, every
        ready note is imported.
        """
        self.ensure_one()
        if self.dfe_document_ids:
            return self._dfe_linked_notes_ready_to_import()
        return self._dfe_documents_ready_to_import()

    def _dfe_linked_notes_ready_to_import(self):
        """Linked notes of this order that still have no vendor bill."""
        self.ensure_one()
        if self.state not in ("purchase", "done"):
            return self.env["l10n_br_fiscal_dfe.document"]
        documents = self.dfe_document_ids.with_context(
            dfe_purchase_order_id=self.id,
            dfe_purchase_order_state=self.state,
        )
        documents.invalidate_recordset(["dfe_bill_block_reason"])
        eligible = documents.filtered(
            lambda document: not document.dfe_bill_block_reason
        )
        return self._dfe_notes_without_bill(eligible)

    def _dfe_documents_ready_to_import(self):
        """Eligible notes of this supplier that still have no vendor bill."""
        self.ensure_one()
        if self.state not in ("purchase", "done"):
            return self.env["l10n_br_fiscal_dfe.document"]
        documents = self._supplier_dfe_documents().with_context(
            dfe_purchase_order_id=self.id,
            dfe_purchase_order_state=self.state,
        )
        documents.invalidate_recordset(["dfe_bill_block_reason"])
        eligible = documents.filtered(
            lambda document: not document.dfe_bill_block_reason
        )
        return self._dfe_notes_without_bill(eligible)

    def _dfe_notes_without_bill(self, documents):
        """``documents`` that do not already have an open vendor bill."""
        self.ensure_one()
        return documents.filtered(
            lambda document: not self._dfe_open_vendor_bills(document)
        ).sorted("id")

    def _import_dfe_bill(self, document):
        """Create or reuse the vendor bill of ``document`` on this order."""
        self.ensure_one()
        document.ensure_one()
        if self.state not in ("purchase", "done"):
            raise UserError(
                _("Confirm the purchase order before importing the vendor bill.")
            )
        reason = document._get_dfe_bill_block_reason(self)
        if reason:
            raise UserError(reason)
        self._link_dfe_document(document)
        move = self._dfe_vendor_bill(document)
        fiscal = move.fiscal_document_id
        if fiscal:
            # A bill created just above already ran the hook. A reused
            # draft did not, so the same link runs here. Both calls leave
            # an existing purchase line in place.
            move._post_import_move_link(fiscal)
        self._link_dfe_bill_lines(move)
        if not move.invoice_origin:
            move.invoice_origin = self.name
        return move

    def action_import_preselected_dfe_bill(self):
        """Import the only eligible inbox document of this order."""
        self.ensure_one()
        if not self.dfe_preselected_id:
            raise UserError(_("Choose a DF-e document to import the vendor bill."))
        return self.action_import_dfe_bill(self.dfe_preselected_id)

    def action_pdf_preselected_dfe_bill(self):
        """Open the PDF of the only eligible inbox document of this order."""
        self.ensure_one()
        if not self.dfe_preselected_id:
            raise UserError(_("Choose a DF-e document to open the PDF."))
        return self._preview_dfe_pdf(self.dfe_preselected_id)

    def _preview_dfe_pdf(self, document):
        """Open the DANFE or DANFSE in a new tab instead of downloading it."""
        self.ensure_one()
        document.ensure_one()
        action = document.make_pdf()
        if not isinstance(action, dict) or action.get("type") != "ir.actions.act_url":
            return action
        url = action.get("url") or ""
        action = dict(action)
        action["url"] = url.replace("download=true", "download=false")
        action["target"] = "new"
        return action

    def _dfe_reload_action(self):
        """Reload the purchase order already on screen."""
        return {"type": "ir.actions.client", "tag": "soft_reload"}

    def _dfe_import_notification(self, moves):
        """Tell the buyer that the vendor bills were imported, then reload."""
        self.ensure_one()
        names = ", ".join(moves.mapped("display_name"))
        if len(moves) == 1:
            message = _("Draft vendor bill %(bill)s was created from the DF-e.") % {
                "bill": names
            }
        else:
            message = _(
                "Draft vendor bills %(bills)s were created, one for each DF-e."
            ) % {"bills": names}
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Vendor bill imported"),
                "message": message,
                "type": "success",
                "sticky": False,
                "next": self._dfe_reload_action(),
            },
        }

    def action_view_dfe_candidates(self):
        """Open the supplier documents. Opening the list changes nothing."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("DF-es"),
            "res_model": "l10n_br_fiscal_dfe.document",
            "view_mode": "list",
            "views": [
                (
                    self.env.ref(
                        "l10n_br_purchase_dfe."
                        "l10n_br_fiscal_dfe_document_purchase_candidate_list"
                    ).id,
                    "list",
                )
            ],
            "domain": [("id", "in", self.dfe_candidate_ids.ids)],
            "target": "new",
            "context": {
                "dfe_purchase_order_id": self.id,
                "dfe_purchase_order_state": self.state,
                "purchase_order_id": self.id,
                "dfe_preselected_id": self.dfe_preselected_id.id,
                "create": False,
                "edit": False,
                "delete": False,
                "dialog_size": "extra-large",
            },
        }

    def _dfe_vendor_bill(self, document):
        """Reuse the draft vendor bill, or create it from the fiscal document."""
        self.ensure_one()
        complete = document._get_complete_dfe()
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company_id.id,
                "document_key": document.access_key,
                "file": complete.attachment_id.with_context(bin_size=False).datas
                if complete and complete.attachment_id
                else False,
            }
        )
        fiscal_document = wizard._fiscal_document_for_purchase()
        descriptions = {
            line.id: line.name for line in fiscal_document.fiscal_line_ids if line.name
        }
        self._apply_generated_dfe_item_refs(fiscal_document, document)
        self._complete_dfe_fiscal_lines(fiscal_document)
        move = wizard._vendor_bill_for_purchase(fiscal_document)
        for invoice_line in move.invoice_line_ids:
            fiscal = invoice_line.fiscal_document_line_id
            name = descriptions.get(fiscal.id)
            if not name:
                continue
            if invoice_line.name != name:
                invoice_line.name = name
            if fiscal and fiscal.name != name:
                fiscal.name = name
        self._apply_dfe_purchase_products(move)
        self._split_dfe_allocation(move)
        return move

    def _complete_dfe_fiscal_lines(self, fiscal_document):
        """Use the purchase product when the DF-e target is unique.

        An NFS-e often arrives with a description and either no product
        or the company default. When this order has a single product
        line, or ``xPed`` and ``nItemPed`` point at one line, that
        product and its unit are used. A line generated from this DF-e
        keeps that item mark, so the same product rule applies after the
        buyer changes the product. The XML price and description stay.
        Two purchase lines without that mark do not guess.
        """
        self.ensure_one()
        if not fiscal_document:
            return
        self._apply_generated_dfe_item_refs(fiscal_document)
        lines = fiscal_document.fiscal_line_ids
        purchase_lines = self.order_line.filtered(
            lambda line: not line.display_type and line.product_id
        )
        for line in lines:
            vals = {}
            product = line.product_id
            target = self._purchase_line_for_dfe_product(
                line,
                lines,
                purchase_lines,
                self._dfe_document_for_fiscal(fiscal_document),
            )
            if target:
                product = target.product_id
                if line.product_id != product:
                    vals["product_id"] = product.id
                if target.product_uom and line.uom_id != target.product_uom:
                    vals["uom_id"] = target.product_uom.id
            if product and not line.uom_id and "uom_id" not in vals:
                uom = product.uom_po_id or product.uom_id
                if uom:
                    vals["uom_id"] = uom.id
            if not vals:
                continue
            price = line.price_unit
            name = line.name
            line.write(vals)
            restore = {}
            if name and line.name != name:
                restore["name"] = name
            if price and line.price_unit != price:
                restore["price_unit"] = price
            if restore:
                line.write(restore)

    def _apply_dfe_purchase_products(self, move):
        """Put the unique purchase product on the draft bill line.

        A bill imported before the buyer chose the product still holds
        the company default. Reusing that draft writes the purchase
        product and keeps the XML description and price.
        """
        self.ensure_one()
        if not move or move.state != "draft":
            return
        fiscal_document = move.fiscal_document_id
        self._complete_dfe_fiscal_lines(fiscal_document)
        invoice_lines = move.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        purchase_lines = self.order_line.filtered(
            lambda line: not line.display_type and line.product_id
        )
        fiscal_lines = (
            fiscal_document.fiscal_line_ids if fiscal_document else invoice_lines
        )
        for invoice_line in invoice_lines:
            fiscal = invoice_line.fiscal_document_line_id
            source = fiscal or invoice_line
            match_lines = fiscal_lines if fiscal else invoice_lines
            target = self._purchase_line_for_dfe_product(
                source,
                match_lines,
                purchase_lines,
                self._dfe_document_for_fiscal(fiscal_document),
            )
            open_lines = self._dfe_open_lines_for_document(
                self._dfe_document_for_fiscal(fiscal_document)
            )
            if not target and len(invoice_lines) == 1 and len(open_lines) == 1:
                target = open_lines
            if not target or invoice_line.product_id == target.product_id:
                continue
            name = invoice_line.name
            price = invoice_line.price_unit
            vals = {"product_id": target.product_id.id}
            if target.product_uom:
                vals["product_uom_id"] = target.product_uom.id
            invoice_line.write(vals)
            restore = {}
            if name and invoice_line.name != name:
                restore["name"] = name
            if price and invoice_line.price_unit != price:
                restore["price_unit"] = price
            if restore:
                invoice_line.write(restore)

    def _dfe_line_kind(self, product):
        """``service`` or ``goods`` for a product that can join an allocation."""
        if not product:
            return False
        return "service" if product.type == "service" else "goods"

    def _dfe_quantities_match(self, purchase_lines, quantity):
        """True when the purchase quantities add up to the XML quantity."""
        precision = self.env["decimal.precision"].precision_get(
            "Product Unit of Measure"
        )
        purchase_qty = sum(purchase_lines.mapped("product_qty"))
        return not float_compare(
            purchase_qty, quantity or 0.0, precision_digits=precision
        )

    def _dfe_line_amount(self, line):
        """Amount of a fiscal line or of a fill preview line."""
        if "price_gross" in line._fields and line.price_gross:
            return line.price_gross
        quantity = line.quantity if "quantity" in line._fields else line.product_qty
        return (quantity or 0.0) * (line.price_unit or 0.0)

    def _dfe_uom_precision(self):
        return self.env["decimal.precision"].precision_get("Product Unit of Measure")

    def _dfe_pack_purchase_lines_onto_xml(self, xml_lines, purchase_lines):
        """Assign whole purchase lines to XML lines of the same product.

        The purchase lines keep their own quantity. A purchase line that
        would spill into the next XML line is not packed.
        """
        precision = self._dfe_uom_precision()
        xml_lines = xml_lines.sorted("id")
        purchase_lines = purchase_lines.sorted(
            key=lambda line: (line.sequence, line.id)
        )
        if not xml_lines or not purchase_lines:
            return []
        packed = []
        index = 0
        remaining = xml_lines[0].quantity or 0.0
        last_index = len(xml_lines) - 1
        for purchase_line in purchase_lines:
            while (
                index < last_index
                and float_compare(remaining, 0.0, precision_digits=precision) <= 0
            ):
                index += 1
                remaining = xml_lines[index].quantity or 0.0
            quantity = purchase_line.product_qty
            if float_compare(quantity, remaining, precision_digits=precision) > 0:
                return []
            packed.append((purchase_line, xml_lines[index]))
            remaining -= quantity
        if index != last_index:
            return []
        if float_compare(remaining, 0.0, precision_digits=precision):
            return []
        return packed

    def _dfe_goods_allocation_map(self, xml_lines, purchase_lines):
        """Packed purchase lines when every goods product group matches."""
        if not xml_lines or not purchase_lines:
            return []
        if any(not line.product_id for line in xml_lines) or any(
            not line.product_id for line in purchase_lines
        ):
            return []
        if any(self._dfe_line_kind(line.product_id) != "goods" for line in xml_lines):
            return []
        if any(
            self._dfe_line_kind(line.product_id) != "goods" for line in purchase_lines
        ):
            return []
        xml_products = xml_lines.mapped("product_id")
        purchase_products = purchase_lines.mapped("product_id")
        if set(xml_products.ids) != set(purchase_products.ids):
            return []
        packed = []
        precision = self.currency_id.decimal_places or 2
        for product in xml_products:
            xml_group = xml_lines.filtered(
                lambda line, product=product: line.product_id == product
            )
            purchase_group = purchase_lines.filtered(
                lambda line, product=product: line.product_id == product
            )
            xml_qty = sum(xml_group.mapped("quantity"))
            if not self._dfe_quantities_match(purchase_group, xml_qty):
                return []
            xml_amount = sum(self._dfe_line_amount(line) for line in xml_group)
            purchase_amount = sum(purchase_group.mapped("price_subtotal"))
            if float_compare(purchase_amount, xml_amount, precision_digits=precision):
                return []
            group_packed = self._dfe_pack_purchase_lines_onto_xml(
                xml_group, purchase_group
            )
            if not group_packed:
                return []
            packed.extend(group_packed)
        packed.sort(key=lambda pair: (pair[0].sequence, pair[0].id))
        return packed

    def _dfe_goods_groups_need_allocation(self, xml_lines, packed):
        """True when the packed purchase lines should replace the XML lines."""
        if not packed:
            return False
        if len(packed) != len(xml_lines):
            return True
        product_ids = xml_lines.mapped("product_id").ids
        return len(xml_lines) != len(product_ids)

    def _dfe_allocation_targets(self, move):
        """Purchase lines, bill lines and XML amount when a split applies."""
        empty = (
            self.env["purchase.order.line"],
            self.env["account.move.line"],
            self.env["l10n_br_fiscal.document.line"],
            0.0,
        )
        if not move or move.state != "draft":
            return empty
        fiscal_document = move.fiscal_document_id
        if not fiscal_document or len(fiscal_document.fiscal_line_ids) != 1:
            return empty
        invoice_lines = move.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        billed_here = invoice_lines.purchase_line_id
        document = self._dfe_document_for_fiscal(fiscal_document)
        fiscal_line = fiscal_document.fiscal_line_ids
        kind = self._dfe_line_kind(fiscal_line.product_id)
        if not kind:
            return empty
        purchase_lines = self.order_line.filtered(
            lambda line: self._dfe_allocation_line(line, billed_here)
            and self._dfe_line_kind(line.product_id) == kind
            and (
                not document
                or not line.dfe_document_id
                or line.dfe_document_id == document
            )
        ).sorted(key=lambda line: (line.sequence, line.id))
        if len(purchase_lines) < 2 or any(
            not line.product_qty for line in purchase_lines
        ):
            return empty
        xml_amount = fiscal_line.price_gross or (
            (fiscal_line.quantity or 0.0) * (fiscal_line.price_unit or 0.0)
        )
        purchase_total = sum(purchase_lines.mapped("price_subtotal"))
        precision = self.currency_id.decimal_places or 2
        if float_compare(purchase_total, xml_amount, precision_digits=precision):
            return empty
        if kind == "goods" and not self._dfe_quantities_match(
            purchase_lines, fiscal_line.quantity
        ):
            return empty
        if len(invoice_lines) != 1:
            allocated_here = invoice_lines.filtered(
                lambda line: line.purchase_line_id in purchase_lines
            )
            if len(invoice_lines) != len(purchase_lines) or len(allocated_here) != len(
                purchase_lines
            ):
                return empty
        return purchase_lines, invoice_lines, fiscal_line, xml_amount

    def _split_dfe_allocation(self, move):
        """Split one DF-e line across the order lines it already covers.

        The XML keeps one item. The buyer may have that item on several
        purchase lines. Service lines split when their amounts add up to
        the note. Goods lines split when both the quantities and the
        amounts add up. Several goods lines follow the same rule, grouped
        by product, when each purchase line fits in one XML line. A line
        already billed on this same draft stays in the split, because
        the import can attach the XML line to a purchase line before the
        allocation runs. A different total or quantity stays on the XML
        lines. Each bill line keeps its own fiscal line, because the
        bill line reads quantity, price and taxes from that fiscal line.
        The stored tax amounts follow the same share, and the last line
        takes the remainder.
        """
        self.ensure_one()
        purchase_lines, invoice_lines, fiscal_line, xml_amount = (
            self._dfe_allocation_targets(move)
        )
        if not purchase_lines:
            self._split_dfe_goods_groups(move)
            return
        fiscal_document = fiscal_line.document_id
        snapshot = self._dfe_allocation_snapshot(fiscal_line)
        allocated = dict.fromkeys(snapshot, 0.0)
        fiscal_lines = fiscal_line
        for _purchase_line in purchase_lines[1:]:
            fiscal_lines |= fiscal_line.copy({"document_id": fiscal_document.id})
        last_index = len(purchase_lines) - 1
        for index, purchase_line in enumerate(purchase_lines):
            target = fiscal_lines[index]
            ratio = purchase_line.price_subtotal / xml_amount if xml_amount else 0.0
            amounts = self._dfe_allocation_amounts(
                snapshot,
                allocated,
                ratio,
                remainder=index == last_index,
            )
            self._write_dfe_allocation_line(
                target, purchase_line, amounts, position=index + 1
            )
            for name, value in amounts.items():
                allocated[name] = allocated.get(name, 0.0) + value
        if len(invoice_lines) == len(purchase_lines):
            for purchase_line, target in zip(purchase_lines, fiscal_lines, strict=True):
                invoice_line = invoice_lines.filtered(
                    lambda line, purchase_line=purchase_line: (
                        line.purchase_line_id == purchase_line
                    )
                )
                if len(invoice_line) != 1:
                    return
                self._write_dfe_allocation_invoice_line(
                    invoice_line, purchase_line, target
                )
            return
        if len(invoice_lines) != 1:
            return
        invoice_line = invoice_lines
        self._write_dfe_allocation_invoice_line(
            invoice_line, purchase_lines[0], fiscal_lines[0]
        )
        for purchase_line, target in zip(
            purchase_lines[1:], fiscal_lines[1:], strict=True
        ):
            created = self.env["account.move.line"].create(
                {
                    "move_id": move.id,
                    "display_type": "product",
                    "fiscal_document_line_id": target.id,
                    "product_id": purchase_line.product_id.id,
                    "name": purchase_line.name or purchase_line.product_id.display_name,
                    "quantity": purchase_line.product_qty,
                    "price_unit": self._dfe_allocation_price(purchase_line),
                    "purchase_line_id": purchase_line.id,
                }
            )
            self._write_dfe_allocation_invoice_line(created, purchase_line, target)

    def _dfe_goods_group_purchase_lines(self, move):
        """Open goods lines this draft bill may still allocate."""
        invoice_lines = move.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        billed_here = invoice_lines.purchase_line_id
        document = self._dfe_document_for_fiscal(move.fiscal_document_id)
        purchase_lines = self.order_line.filtered(
            lambda line: self._dfe_allocation_line(line, billed_here)
            and self._dfe_line_kind(line.product_id) == "goods"
            and (
                not document
                or not line.dfe_document_id
                or line.dfe_document_id == document
            )
        ).sorted(key=lambda line: (line.sequence, line.id))
        return invoice_lines, purchase_lines

    def _spread_dfe_goods_fiscal_lines(self, packed, fiscal_document):
        """Split each XML line across the purchase lines packed onto it."""
        mapping = {}
        grouped = {}
        for purchase_line, xml_line in packed:
            grouped.setdefault(xml_line.id, []).append(purchase_line)
        for xml_id, purchase_lines in grouped.items():
            xml_line = fiscal_document.fiscal_line_ids.browse(xml_id)
            snapshot = self._dfe_allocation_snapshot(xml_line)
            xml_amount = self._dfe_line_amount(xml_line)
            allocated = dict.fromkeys(snapshot, 0.0)
            fiscal_lines = xml_line
            for _purchase_line in purchase_lines[1:]:
                fiscal_lines |= xml_line.copy({"document_id": fiscal_document.id})
            last_index = len(purchase_lines) - 1
            for index, purchase_line in enumerate(purchase_lines):
                target = fiscal_lines[index]
                ratio = purchase_line.price_subtotal / xml_amount if xml_amount else 0.0
                amounts = self._dfe_allocation_amounts(
                    snapshot,
                    allocated,
                    ratio,
                    remainder=index == last_index,
                )
                self._write_dfe_allocation_line(
                    target, purchase_line, amounts, position=index + 1
                )
                for name, value in amounts.items():
                    allocated[name] = allocated.get(name, 0.0) + value
                mapping[purchase_line.id] = target
        return mapping

    def _rewrite_dfe_goods_bill_lines(self, move, invoice_lines, packed, mapping):
        """Write the packed purchase lines onto the draft bill."""
        purchase_ids = {purchase_line.id for purchase_line, _xml in packed}
        linked = invoice_lines.filtered("purchase_line_id")
        if (
            len(invoice_lines) == len(packed)
            and len(linked) == len(packed)
            and set(linked.purchase_line_id.ids) == purchase_ids
        ):
            for purchase_line, _xml in packed:
                invoice_line = invoice_lines.filtered(
                    lambda line, purchase_line=purchase_line: (
                        line.purchase_line_id == purchase_line
                    )
                )
                if len(invoice_line) != 1:
                    return
                self._write_dfe_allocation_invoice_line(
                    invoice_line, purchase_line, mapping[purchase_line.id]
                )
            return
        if invoice_lines:
            invoice_lines.with_context(check_move_validity=False).write(
                {"fiscal_document_line_id": False}
            )
            invoice_lines.with_context(check_move_validity=False).unlink()
        for purchase_line, _xml in packed:
            created = self.env["account.move.line"].create(
                {
                    "move_id": move.id,
                    "display_type": "product",
                    "fiscal_document_line_id": mapping[purchase_line.id].id,
                    "product_id": purchase_line.product_id.id,
                    "name": purchase_line.name or purchase_line.product_id.display_name,
                    "quantity": purchase_line.product_qty,
                    "price_unit": self._dfe_allocation_price(purchase_line),
                    "purchase_line_id": purchase_line.id,
                }
            )
            self._write_dfe_allocation_invoice_line(
                created, purchase_line, mapping[purchase_line.id]
            )

    def _split_dfe_goods_groups(self, move):
        """Rewrite the bill to the purchase lines of each matching goods group.

        Several goods lines on the note can cover several purchase lines
        of the same products. The group matches when quantity and amount
        add up, and each purchase line fits in one XML line. The bill
        then follows the purchase lines.
        """
        self.ensure_one()
        if not move or move.state != "draft":
            return
        fiscal_document = move.fiscal_document_id
        if not fiscal_document or len(fiscal_document.fiscal_line_ids) < 2:
            return
        invoice_lines, purchase_lines = self._dfe_goods_group_purchase_lines(move)
        packed = self._dfe_goods_allocation_map(
            fiscal_document.fiscal_line_ids, purchase_lines
        )
        if not self._dfe_goods_groups_need_allocation(
            fiscal_document.fiscal_line_ids, packed
        ):
            return
        mapping = self._spread_dfe_goods_fiscal_lines(packed, fiscal_document)
        self._rewrite_dfe_goods_bill_lines(move, invoice_lines, packed, mapping)

    def _dfe_allocation_price(self, purchase_line):
        """Unit price that keeps the purchase line total at its quantity."""
        quantity = purchase_line.product_qty
        if not quantity:
            return purchase_line.price_unit
        return purchase_line.price_subtotal / quantity

    def _dfe_allocation_snapshot(self, fiscal_line):
        """Stored tax amounts of the XML line, before the split."""
        snapshot = {}
        for name, field in fiscal_line._fields.items():
            if field.type != "monetary" or not field.store:
                continue
            if field.compute and field.readonly:
                continue
            snapshot[name] = fiscal_line[name] or 0.0
        return snapshot

    def _dfe_allocation_amounts(self, snapshot, allocated, ratio, remainder=False):
        currency = self.currency_id or self.company_id.currency_id
        amounts = {}
        for name, original in snapshot.items():
            if remainder:
                amounts[name] = currency.round(original - allocated.get(name, 0.0))
            else:
                amounts[name] = currency.round(original * ratio)
        return amounts

    def _write_dfe_allocation_line(
        self, fiscal_line, purchase_line, amounts, position=1
    ):
        """Write one allocated fiscal line, including its purchase item.

        The later product pass matches the stored item, so each
        allocated line cites its own purchase line and keeps that
        line's product.
        """
        price_unit = self._dfe_allocation_price(purchase_line)
        values = {
            "product_id": purchase_line.product_id.id,
            "name": purchase_line.name or purchase_line.product_id.display_name,
            "quantity": purchase_line.product_qty,
            "price_unit": price_unit,
        }
        if purchase_line.product_uom and "uom_id" in fiscal_line._fields:
            values["uom_id"] = purchase_line.product_uom.id
        if "fiscal_quantity" in fiscal_line._fields:
            values["fiscal_quantity"] = purchase_line.product_qty
        if "fiscal_price" in fiscal_line._fields:
            values["fiscal_price"] = price_unit
        if "partner_order" in fiscal_line._fields:
            values["partner_order"] = (
                purchase_line.partner_order or self.name or ""
            ).strip()
            values["partner_order_line"] = (
                purchase_line.partner_order_line or str(position)
            ).strip()
        values.update(amounts)
        fiscal_line.write(values)
        fiscal_line.write(amounts)

    def _write_dfe_allocation_invoice_line(self, invoice_line, purchase_line, fiscal):
        values = {
            "product_id": purchase_line.product_id.id,
            "name": purchase_line.name or purchase_line.product_id.display_name,
            "quantity": purchase_line.product_qty,
            "price_unit": self._dfe_allocation_price(purchase_line),
            "purchase_line_id": purchase_line.id,
            "fiscal_document_line_id": fiscal.id,
        }
        if purchase_line.product_uom:
            values["product_uom_id"] = purchase_line.product_uom.id
        account = purchase_line.product_id.product_tmpl_id.get_product_accounts(
            fiscal_pos=invoice_line.move_id.fiscal_position_id
        ).get("expense")
        if account:
            values["account_id"] = account.id
        if purchase_line.analytic_distribution:
            values["analytic_distribution"] = purchase_line.analytic_distribution
        invoice_line.write(values)
        invoice_line.write(
            {
                "name": values["name"],
                "quantity": values["quantity"],
                "price_unit": values["price_unit"],
            }
        )

    def _purchase_line_for_dfe_product(
        self, fiscal_line, fiscal_lines, purchase_lines, document=None
    ):
        """Purchase line that supplies the internal product of this DF-e line."""
        self.ensure_one()
        xped = ""
        item = ""
        if "partner_order" in fiscal_line._fields:
            xped = (fiscal_line.partner_order or "").strip()
            item = (fiscal_line.partner_order_line or "").strip()
        targets = self._xped_purchase_lines(xped, item, document)
        if xped and item and len(targets) == 1:
            return targets
        open_lines = purchase_lines.filtered(
            lambda line: self._open_product_line(line)
            and (
                not document
                or not line.dfe_document_id
                or line.dfe_document_id == document
            )
        )
        if (
            len(fiscal_lines) == 1
            and fiscal_line in fiscal_lines
            and len(open_lines) == 1
        ):
            return open_lines
        product = fiscal_line.product_id
        same_fiscal = fiscal_lines.filtered(
            lambda line, product=product: line.product_id == product
        )
        same_purchase = open_lines.filtered(
            lambda line, product=product: line.product_id == product
        )
        if product and len(same_fiscal) == 1 and len(same_purchase) == 1:
            return same_purchase
        return self.env["purchase.order.line"]

    def _stamp_dfe_item_refs(self, document, lines=None):
        """Keep the DF-e item that originated each generated line.

        The XML pair wins when the note already cites the order. Otherwise
        the line stores this order and the item position on that note. A
        later import can then match the same item even if the buyer
        changes the product. Only the lines filled from this note are
        stamped, so another note on the same order keeps its own items.
        """
        self.ensure_one()
        document.ensure_one()
        if lines is None:
            lines = self.order_line.filtered(lambda line: not line.display_type)
        lines = lines.sorted(key=lambda line: (line.sequence, line.id))
        refs = document._dfe_item_refs()
        fiscal_lines = document.fiscal_document_id.fiscal_line_ids
        use_fiscal = bool(fiscal_lines) and len(fiscal_lines) == len(lines)
        for position, line in enumerate(lines, start=1):
            xml_order, xml_item = (
                refs[position - 1] if position <= len(refs) else ("", "")
            )
            fiscal_order = ""
            fiscal_item = ""
            if use_fiscal:
                fiscal = fiscal_lines[position - 1]
                fiscal_order = (fiscal.partner_order or "").strip()
                fiscal_item = (fiscal.partner_order_line or "").strip()
            line.write(
                {
                    "partner_order": xml_order or fiscal_order or self.name,
                    "partner_order_line": xml_item or fiscal_item or str(position),
                    "dfe_document_id": document.id,
                }
            )

    def _apply_generated_dfe_item_refs(self, fiscal_document, document=None):
        """Copy the stored DF-e item onto a fiscal line that has no XML pair.

        The XML pair stays when the note already cites an order. The stored
        mark is used only for a DF-e linked to this order, and only when
        one purchase line of that note still holds that item. A single
        NFS-e line is not given item 1 when that note still covers several
        purchase lines: that mark would bill the first line and leave the
        allocation out.
        """
        self.ensure_one()
        fiscal_lines = fiscal_document.fiscal_line_ids if fiscal_document else False
        if not fiscal_lines or "partner_order" not in fiscal_lines._fields:
            return
        document = document or self._dfe_document_for_fiscal(fiscal_document)
        if not document or document not in self.dfe_document_ids:
            return
        fiscal_key = (fiscal_document.document_key or "").replace(" ", "")
        document_key = (document.access_key or "").replace(" ", "")
        if fiscal_key and document_key and fiscal_key != document_key:
            return
        lines = self.order_line.filtered(lambda line: not line.display_type)
        stamped = lines.filtered(lambda line: line.dfe_document_id == document)
        if stamped:
            lines = stamped
        elif len(self.dfe_document_ids) != 1:
            return
        if len(fiscal_lines) != len(lines):
            return
        for position, fiscal_line in enumerate(
            fiscal_document.fiscal_line_ids, start=1
        ):
            if (fiscal_line.partner_order or "").strip() and (
                fiscal_line.partner_order_line or ""
            ).strip():
                continue
            targets = lines.filtered(
                lambda line, position=position: self._same_purchase_item(
                    line.partner_order_line, str(position)
                )
            )
            if len(targets) != 1:
                continue
            fiscal_line.write(
                {
                    "partner_order": (targets.partner_order or self.name).strip(),
                    "partner_order_line": (
                        targets.partner_order_line or str(position)
                    ).strip(),
                }
            )

    def _link_dfe_bill_lines(self, move):
        """Link bill lines to this order when the target is unique.

        ``xPed`` and ``nItemPed`` win. A line generated from this DF-e
        already stores that pair. Otherwise a product links only when
        it remains on one bill line and one purchase line. A line already
        judged by the order name and the item position is left as the
        purchase module decided. Amount is not used. An ambiguous pair,
        including the last remaining pair of the same product, stays
        unlinked. A line already invoiced is ignored. A line filled
        from another note stays reserved for that note.
        """
        self.ensure_one()
        document = self._dfe_document_for_fiscal(move.fiscal_document_id)
        self._apply_generated_dfe_item_refs(move.fiscal_document_id, document)
        invoice_lines = move.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
            and not line.purchase_line_id
        )
        purchase_lines = self._dfe_open_lines_for_document(document)
        purchase_lines -= move.invoice_line_ids.purchase_line_id
        matched_purchase = self.env["purchase.order.line"]
        matched_invoice = self.env["account.move.line"]
        for invoice_line in invoice_lines:
            xped, item = self._invoice_line_xped(invoice_line)
            targets = (
                self._xped_purchase_lines(xped, item, document).filtered(
                    self._open_product_line
                )
                - matched_purchase
            )
            if xped and item and len(targets) == 1:
                invoice_line.purchase_line_id = targets
                matched_purchase |= targets
                matched_invoice |= invoice_line
        remaining_invoice = (invoice_lines - matched_invoice).filtered(
            lambda line: not self._cited_by_position(line)
        )
        remaining_purchase = purchase_lines - matched_purchase
        for product in remaining_invoice.mapped("product_id"):
            same_invoice = remaining_invoice.filtered(
                lambda line, product=product: line.product_id == product
            )
            same_purchase = remaining_purchase.filtered(
                lambda line, product=product: line.product_id == product
            )
            if product and len(same_invoice) == 1 and len(same_purchase) == 1:
                same_invoice.purchase_line_id = same_purchase
                matched_purchase |= same_purchase
        self._refresh_dfe_line_warning()

    def _refresh_dfe_line_warning(self):
        """Warn about every open bill line that still has no purchase line."""
        self.ensure_one()
        unmatched = self.env["account.move.line"]
        for move in self._dfe_open_vendor_bills():
            unmatched |= move.invoice_line_ids.filtered(
                lambda line: line.display_type not in ("line_section", "line_note")
                and not line.purchase_line_id
            )
        if unmatched:
            self.dfe_line_warning = _(
                "Vendor bill lines without a matching purchase line: %(names)s"
            ) % {
                "names": ", ".join(
                    line.name or line.product_id.display_name for line in unmatched
                )
            }
        else:
            self.dfe_line_warning = False

    def _dfe_unique_product_lines(self, document):
        """Order lines whose product appears once on the order and the note."""
        self.ensure_one()
        document.ensure_one()
        products = document._dfe_preview_products()
        if not products:
            return self.env["purchase.order.line"]
        order_lines = self.order_line.filtered(
            lambda line: not line.display_type and line.product_id
        )
        matched = self.env["purchase.order.line"]
        for product in products:
            same_note = products.filtered(lambda item, product=product: item == product)
            same_order = order_lines.filtered(
                lambda line, product=product: line.product_id == product
            )
            if len(same_note) == 1 and len(same_order) == 1:
                matched |= same_order
        return matched

    def _dfe_document_for_fiscal(self, fiscal_document):
        """Inbox document of this order whose key matches ``fiscal_document``."""
        self.ensure_one()
        if not fiscal_document:
            return self.env["l10n_br_fiscal_dfe.document"]
        fiscal_key = (fiscal_document.document_key or "").replace(" ", "")
        if not fiscal_key:
            return self.dfe_document_id
        return self.dfe_document_ids.filtered(
            lambda document: (document.access_key or "").replace(" ", "") == fiscal_key
        )[:1]

    def _cited_by_position(self, invoice_line):
        """True when the purchase module already judged this line.

        An order name or vendor reference plus an item is the position
        rule. A product that does not sit at that position stays
        unlinked. Matching the same product on another line would undo
        that refusal.
        """
        xped, item = self._invoice_line_xped(invoice_line)
        if not xped or not item:
            return False
        refs = {(self.name or "").strip(), (self.partner_ref or "").strip()}
        refs.discard("")
        return xped in refs

    def _invoice_line_xped(self, invoice_line):
        fiscal = invoice_line.fiscal_document_line_id
        source = (
            fiscal if fiscal and "partner_order" in fiscal._fields else invoice_line
        )
        if "partner_order" not in source._fields:
            return "", ""
        return (
            (source.partner_order or "").strip(),
            (source.partner_order_line or "").strip(),
        )

    def _xped_purchase_lines(self, xped, item, document=None):
        self.ensure_one()
        if not xped or not item:
            return self.env["purchase.order.line"]
        order_refs = {(self.name or "").strip(), (self.partner_ref or "").strip()}

        def matches(line):
            line_item = (line.partner_order_line or "").strip()
            if not self._same_purchase_item(line_item, item):
                return False
            line_xped = (line.partner_order or "").strip()
            if line_xped:
                return line_xped == xped
            return xped in order_refs

        lines = self.order_line.filtered(
            lambda line: not line.display_type and line.product_id and matches(line)
        )
        if document:
            lines = lines.filtered(
                lambda line: not line.dfe_document_id
                or line.dfe_document_id == document
            )
            stamped = lines.filtered(lambda line: line.dfe_document_id == document)
            if stamped:
                return stamped
        return lines

    @staticmethod
    def _same_purchase_item(left, right):
        """Match nItemPed ``1`` and ``001`` without collapsing a text item.

        A numeric item is the same position with or without leading zeros.
        Anything else, such as ``A``, stays an exact text match. ``int()``
        alone would turn that text into no match.
        """
        left = (left or "").strip()
        right = (right or "").strip()
        if left == right:
            return True
        if left.isdigit() and right.isdigit():
            return int(left) == int(right)
        return False

    def _open_product_line(self, line):
        """Product line that can still be billed.

        ``qty_to_invoice`` is zero both before the receipt and after the
        line was invoiced. Only the second case stays out, so the same
        purchase line is not billed twice.
        """
        if line.display_type or not line.product_id:
            return False
        if line.qty_invoiced and line.qty_to_invoice <= 0:
            return False
        return True

    def _dfe_open_lines_for_document(self, document=None):
        """Open purchase lines this DF-e may still bill.

        A line filled from another note stays reserved for that note.
        Unique product and the single open line do not take it.
        """
        self.ensure_one()
        lines = self.order_line.filtered(self._open_product_line)
        if not document:
            return lines
        return lines.filtered(
            lambda line: not line.dfe_document_id or line.dfe_document_id == document
        )

    def _dfe_allocation_line(self, line, billed_here):
        """Open service line, or a line already billed on this draft."""
        if line.display_type or not line.product_id:
            return False
        return self._open_product_line(line) or line in billed_here

    def _dfe_source_cancel_alert_user(self):
        """Buyer who should treat the cancelled linked document."""
        self.ensure_one()
        buyer = self.user_id.filtered(lambda user: user.active and not user.share)
        if buyer:
            return buyer[:1]
        creator = self.create_uid.filtered(
            lambda user: (
                user.active
                and not user.share
                and user != self.env.ref("base.user_root")
            )
        )
        if creator:
            return creator[:1]
        return self.env.user

    def _schedule_dfe_source_cancel_alert(self, inbox):
        """Leave one pending activity when the linked source document is cancelled.

        Processing the same cancellation again does not add another
        activity or chatter note. The purchase order itself is not cancelled.
        """
        self.ensure_one()
        activity_type = self.env.ref(
            "l10n_br_purchase_dfe.mail_activity_dfe_linked_order_cancelled_at_source"
        )
        if self.activity_ids.filtered(
            lambda activity: activity.activity_type_id == activity_type
        ):
            return
        note = inbox._linked_order_source_cancel_message(self)
        self.message_post(body=note, subtype_xmlid="mail.mt_note")
        user = self._dfe_source_cancel_alert_user()
        self.activity_schedule(
            "l10n_br_purchase_dfe.mail_activity_dfe_linked_order_cancelled_at_source",
            summary=_("Fiscal document cancelled at the source"),
            note=note,
            user_id=user.id,
        )


class PurchaseOrderLine(models.Model):
    _inherit = "purchase.order.line"

    dfe_document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.document",
        string="DF-e Document",
        copy=False,
        index=True,
        ondelete="set null",
        help="Inbox document that filled this line. Empty when the buyer "
        "typed the line.",
    )

    def _apply_dfe_fiscal_taxes(self, fiscal_taxes):
        """Keep the rates parsed from the DF-e.

        Creating the line maps the fiscal operation, so a service picks
        the product taxes (ISSQN 5% and the federal ones) instead of the
        rate in the XML. The vendor bill keeps the XML rate because the
        document is imported. Put the same taxes back once that mapping
        has run, the same way the XML price is restored.
        """
        self.ensure_one()
        if not fiscal_taxes:
            return
        self.fiscal_tax_ids = fiscal_taxes
        if self.fiscal_operation_line_id:
            self.taxes_id = fiscal_taxes.account_taxes(
                user_type="purchase",
                fiscal_operation=self.fiscal_operation_id,
                company=self.company_id,
            )
