# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class DfeDocument(models.Model):
    _inherit = "l10n_br_fiscal_dfe.document"

    purchase_order_ids = fields.One2many(
        comodel_name="purchase.order",
        inverse_name="dfe_document_id",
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

    @api.depends("purchase_order_ids.state")
    def _compute_utilization(self):
        return super()._compute_utilization()

    def _open_purchase_orders(self):
        """Purchase orders generated from this document that are still in use."""
        self.ensure_one()
        return self.purchase_order_ids.filtered(lambda order: order.state != "cancel")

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

    def action_generate_purchase_order(self):
        """Open the import wizard, or the purchase order already generated.

        The wizard is the same one that imports the fiscal document and the
        vendor bill. Import Purchase Order creates the three records. A
        second call reopens the order that is still in use.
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
