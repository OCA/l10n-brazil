# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class PurchaseOrder(models.Model):
    _inherit = "purchase.order"

    dfe_document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.document",
        string="DF-e Document",
        copy=False,
        index=True,
        ondelete="set null",
        help="Inbox document this order was generated from.",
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
    dfe_line_warning = fields.Char(
        help="Purchase lines left without a DF-e line after the last import.",
    )

    @api.depends("partner_id", "company_id")
    def _compute_dfe_candidates(self):
        for order in self:
            documents = order._supplier_dfe_documents()
            # The link block depends on which order is on screen. A link to
            # this order is not a block, so the same bill can be imported again.
            documents.invalidate_recordset(["dfe_bill_block_reason"])
            contextual = documents.with_context(dfe_purchase_order_id=order.id)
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
            order.dfe_preselected_number = False
            order.dfe_preselected_date = False
            order.dfe_preselected_amount = 0.0
            order.dfe_preselected_currency_id = order.currency_id
            if preselected:
                labels = dict(
                    preselected._fields["fiscal_type"]._description_selection(order.env)
                )
                order.dfe_preselected_type = labels.get(preselected.fiscal_type)
                order.dfe_preselected_number = preselected.document_number
                order.dfe_preselected_date = preselected.document_emission_date
                order.dfe_preselected_amount = preselected.document_amount
                order.dfe_preselected_currency_id = (
                    preselected.currency_id or order.currency_id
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

    def action_import_dfe_bill(self, document):
        """Import the vendor bill of an inbox document onto this order.

        The purchase order must already be confirmed. The bill comes from
        the XML. Lines are linked only when the target is unique.
        """
        self.ensure_one()
        document.ensure_one()
        if self.state not in ("purchase", "done"):
            raise UserError(
                _("Confirm the purchase order before importing the vendor bill.")
            )
        reason = document._get_dfe_bill_block_reason(self)
        if reason:
            raise UserError(reason)
        move = self._dfe_vendor_bill(document)
        self._link_dfe_bill_lines(move)
        self.dfe_document_id = document
        if not move.invoice_origin:
            move.invoice_origin = self.name
        return True

    def action_import_preselected_dfe_bill(self):
        """Import the only eligible inbox document of this order."""
        self.ensure_one()
        if not self.dfe_preselected_id:
            raise UserError(_("Choose a DF-e document to import the vendor bill."))
        return self.action_import_dfe_bill(self.dfe_preselected_id)

    def action_view_dfe_candidates(self):
        """Open the supplier documents. Opening the list changes nothing."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("DF-e"),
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
                "purchase_order_id": self.id,
                "dfe_preselected_id": self.dfe_preselected_id.id,
                "create": False,
                "edit": False,
                "delete": False,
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
        return wizard._vendor_bill_for_purchase(fiscal_document)

    def _link_dfe_bill_lines(self, move):
        """Link bill lines to this order when the target is unique.

        ``xPed`` and ``nItemPed`` win. Otherwise a product links only when
        it remains on one bill line and one purchase line. Amount is not
        used. An ambiguous pair, including the last remaining pair of the
        same product, stays unlinked.
        """
        self.ensure_one()
        invoice_lines = move.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        purchase_lines = self.order_line.filtered(
            lambda line: not line.display_type and line.product_id
        )
        matched_purchase = self.env["purchase.order.line"]
        matched_invoice = self.env["account.move.line"]
        for invoice_line in invoice_lines:
            xped, item = self._invoice_line_xped(invoice_line)
            targets = self._xped_purchase_lines(xped, item) - matched_purchase
            if xped and item and len(targets) == 1:
                invoice_line.purchase_line_id = targets
                matched_purchase |= targets
                matched_invoice |= invoice_line
        remaining_invoice = invoice_lines - matched_invoice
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
        unmatched = purchase_lines - matched_purchase
        if unmatched:
            self.dfe_line_warning = _(
                "Purchase lines without a matching DF-e line: %(names)s"
            ) % {
                "names": ", ".join(
                    line.name or line.product_id.display_name for line in unmatched
                )
            }
        else:
            self.dfe_line_warning = False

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

    def _xped_purchase_lines(self, xped, item):
        self.ensure_one()
        if not xped or not item:
            return self.env["purchase.order.line"]
        order_refs = {(self.name or "").strip(), (self.partner_ref or "").strip()}

        def matches(line):
            line_item = (line.partner_order_line or "").strip()
            if line_item != item:
                return False
            line_xped = (line.partner_order or "").strip()
            if line_xped:
                return line_xped == xped
            return xped in order_refs

        return self.order_line.filtered(
            lambda line: not line.display_type and line.product_id and matches(line)
        )
