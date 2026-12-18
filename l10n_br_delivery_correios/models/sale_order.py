# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, models
from odoo.exceptions import UserError


class SaleOrder(models.Model):
    _inherit = "sale.order"

    def _correios_pickings(self):
        """Outgoing, non-cancelled deliveries with a Correios carrier."""
        return self.picking_ids.filtered(
            lambda p: p.picking_type_code == "outgoing"
            and p.state != "cancel"
            and p.carrier_id.delivery_type == "correios"
        )

    def action_correios_generate_prepostagem(self):
        """Open the pre-posting wizard for the Correios deliveries that do not
        have a pre-posting yet."""
        self.ensure_one()
        pickings = self._correios_pickings()
        if not pickings:
            raise UserError(_("This order has no deliveries with a Correios carrier."))
        pending = pickings.filtered(lambda p: not p.carrier_tracking_ref)
        if not pending:
            raise UserError(
                _(
                    "All Correios deliveries of this order already have a "
                    "pre-posting."
                )
            )
        return {
            "type": "ir.actions.act_window",
            "name": _("Generate Correios Pre-posting"),
            "res_model": "correios.prepostagem.wizard",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {"correios_picking_ids": pending.ids},
        }

    def action_correios_print_label(self):
        """Print the Correios label - one per delivery (separate).

        - 1 delivery: downloads the label directly.
        - several: opens the deliveries so the label of each can be downloaded.
        """
        self.ensure_one()
        pickings = self._correios_pickings()
        if not pickings:
            raise UserError(_("This order has no deliveries with a Correios carrier."))
        with_label = pickings.filtered("correios_label_attachment_id")
        if not with_label:
            raise UserError(
                _(
                    "No label generated yet. Click 'Generate Correios "
                    "Pre-posting' first."
                )
            )
        if len(with_label) == 1:
            att = with_label.correios_label_attachment_id
            return {
                "type": "ir.actions.act_url",
                "url": "/web/content/%s?download=true" % att.id,
                "target": "self",
            }
        return {
            "type": "ir.actions.act_window",
            "name": _("Deliveries - download the label of each one"),
            "res_model": "stock.picking",
            "view_mode": "tree,form",
            "domain": [("id", "in", pickings.ids)],
        }
