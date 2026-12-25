# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import time

from odoo import _, fields, models
from odoo.exceptions import UserError


class StockPicking(models.Model):
    _inherit = "stock.picking"

    correios_prepostagem_id = fields.Char(
        string="Correios Pre-posting ID",
        readonly=True,
        copy=False,
    )
    correios_label_attachment_id = fields.Many2one(
        comodel_name="ir.attachment",
        string="Correios Label",
        readonly=True,
        copy=False,
    )
    correios_declarar_valor = fields.Boolean(
        string="Insure (declared value)",
        copy=False,
        help="When enabled, the pre-posting includes the Correios declared "
        "value (insurance) additional service. Defaults from the carrier "
        "setting when the pre-posting is generated through the wizard.",
    )
    correios_valor_declarado = fields.Float(
        string="Declared Value",
        copy=False,
        help="Value to declare for insurance. If empty, the total of the "
        "items is used.",
    )
    correios_service_code = fields.Char(
        string="Correios Service (code)",
        copy=False,
        help="Service code chosen at generation time (overrides the carrier "
        "default).",
    )
    correios_formato = fields.Selection(
        selection=[
            ("1", "Envelope"),
            ("2", "Package/Box"),
            ("3", "Roll/Cylinder"),
        ],
        string="Correios Object Format",
        copy=False,
        help="Packaging type chosen at generation time (overrides the carrier "
        "default).",
    )
    correios_validade = fields.Datetime(
        string="Pre-posting Validity",
        copy=False,
        help="Deadline to post the object (default 72h). INFORMATIVE field "
        "(internal control): the Correios pre-posting API does not accept a "
        "validity value, it is computed by Correios.",
    )

    def _correios_unit_price(self, product):
        """Unit price used to declare content/insurance.

        Uses the Sale Order line price; falls back to the list price.
        """
        self.ensure_one()
        if self.sale_id:
            line = self.sale_id.order_line.filtered(
                lambda sol: sol.product_id == product and not sol.is_delivery
            )[:1]
            if line:
                return line.price_unit
        return product.list_price

    def _correios_declared_value(self):
        """Declared value of the delivery.

        Sum of its products at the Sale Order price, using the done quantity
        or, when not validated yet, the demand. Avoids a zeroed value
        (quantity_done=0) and the list price.
        """
        self.ensure_one()
        total = 0.0
        for move in self.move_ids:
            if move.product_id.type == "service":
                continue
            qty = move.quantity_done or move.product_uom_qty
            if qty <= 0:
                continue
            total += self._correios_unit_price(move.product_id) * qty
        return round(total, 2)

    def action_correios_generate_prepostagem(self):
        """Open the pre-posting wizard for this delivery."""
        for picking in self:
            if picking.carrier_id.delivery_type != "correios":
                raise UserError(
                    _(
                        "Set a Correios delivery method on this transfer "
                        "before generating the pre-posting."
                    )
                )
            if picking.carrier_tracking_ref:
                raise UserError(
                    _("This transfer already has a pre-posting (tracking %s).")
                    % picking.carrier_tracking_ref
                )
        return {
            "type": "ir.actions.act_window",
            "name": _("Generate Correios Pre-posting"),
            "res_model": "correios.prepostagem.wizard",
            "view_mode": "form",
            "views": [(False, "form")],
            "target": "new",
            "context": {"correios_picking_ids": self.ids},
        }

    def action_correios_download_label(self):
        """Manually (re)download the label, in case the asynchronous
        generation was still processing when the delivery was validated."""
        for picking in self:
            if not picking.carrier_tracking_ref:
                raise UserError(
                    _(
                        "This transfer has no Correios object code. Validate "
                        "the delivery with a Correios delivery method first."
                    )
                )
            client = picking.carrier_id._correios_get_client()
            # Prefer the per-volume object codes stored on the packages; fall
            # back to the single carrier_tracking_ref.
            codes = picking.move_line_ids.result_package_id.filtered(
                "correios_codigo_objeto"
            ).mapped("correios_codigo_objeto")
            if not codes:
                codes = [
                    c.strip()
                    for c in picking.carrier_tracking_ref.split(",")
                    if c.strip()
                ]
            picking._correios_fetch_label(client, codes=codes)
        return True

    def _correios_fetch_label(self, client, codes=None):
        """Request the asynchronous label, wait briefly and download it,
        attaching the PDF to the picking. Several object codes are accepted:
        Correios returns a single PDF with all the labels."""
        self.ensure_one()
        # sudo: the posting-card/user credentials are restricted to Inventory
        # managers, but any stock user may (re)generate the label.
        carrier = self.carrier_id.sudo()
        codes = codes or [self.carrier_tracking_ref]
        receipt = client.request_label(
            codes,
            carrier.correios_id_correios or carrier.correios_usuario,
            carrier.correios_cartao_postagem,
            tipo_rotulo=carrier.correios_tipo_rotulo or "P",
            formato_rotulo=carrier.correios_formato_rotulo or "ET",
        )
        id_recibo = receipt.get("idRecibo")
        if not id_recibo:
            raise UserError(
                _("Correios did not return the label receipt: %s") % receipt
            )

        # Single short attempt: the label is generated asynchronously by
        # Correios. A long blocking loop would hold the transaction and the
        # worker, so when it is not ready yet we ask the user to re-trigger it
        # with the "Download Correios Label" button.
        time.sleep(2)
        last = client.download_label(id_recibo)
        pdf_b64 = last.get("dados")
        if not pdf_b64:
            raise UserError(
                _(
                    "Label still being processed by Correios "
                    "(receipt %(recibo)s). Use the 'Download Correios Label' "
                    "button shortly. Response: %(ret)s"
                )
                % {"recibo": id_recibo, "ret": last}
            )

        filename = last.get("nome") or (
            "correios_label_%s.pdf" % self.carrier_tracking_ref
        )
        attachment = self.env["ir.attachment"].create(
            {
                "name": filename,
                "type": "binary",
                "datas": pdf_b64,
                "res_model": "stock.picking",
                "res_id": self.id,
                "mimetype": "application/pdf",
            }
        )
        self.correios_label_attachment_id = attachment
        self.message_post(
            body=_("Correios label generated."),
            attachment_ids=[attachment.id],
        )
        return attachment
