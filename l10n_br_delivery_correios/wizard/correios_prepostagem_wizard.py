# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError


class CorreiosPrepostagemWizard(models.TransientModel):
    _name = "correios.prepostagem.wizard"
    _description = "Generate Correios Pre-posting"

    picking_ids = fields.Many2many(comodel_name="stock.picking", string="Deliveries")
    line_ids = fields.One2many(
        comodel_name="correios.prepostagem.wizard.line",
        inverse_name="wizard_id",
        string="Delivery Lines",
    )
    remetente = fields.Char(string="Sender", readonly=True)
    codigo_servico = fields.Selection(
        selection="_get_service_selection",
        string="Service",
        help="Correios service. The default comes from the carrier (e.g. 03220 "
        "SEDEX CONTRATO AG); it can be changed here.",
    )
    correios_formato = fields.Selection(
        selection=[
            ("1", "Envelope"),
            ("2", "Package/Box"),
            ("3", "Roll/Cylinder"),
        ],
        string="Packaging Type",
        default="2",
    )
    validade = fields.Datetime(
        string="Pre-posting Validity",
        help="Deadline to post (default: 72h). Informative: the validity is "
        "computed by Correios; the API does not accept this field.",
    )
    contratar_seguro = fields.Boolean(
        string="Insure (declared value)",
        help="Defaults from the carrier's 'Declare Value' setting.",
    )

    @api.model
    def _get_service_selection(self):
        return self.env["delivery.carrier"]._get_correios_service_selection()

    @api.model
    def default_get(self, fields_list):
        res = super().default_get(fields_list)
        ids = self.env.context.get("correios_picking_ids") or []
        pickings = (
            self.env["stock.picking"]
            .browse(ids)
            .filtered(
                lambda p: p.carrier_id.delivery_type == "correios"
                and not p.carrier_tracking_ref
            )
        )
        carrier = pickings[:1].carrier_id
        first = pickings[:1]
        sender = (
            first.picking_type_id.warehouse_id.partner_id or first.company_id.partner_id
        )
        res.update(
            {
                "picking_ids": [(6, 0, pickings.ids)],
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "picking_id": p.id,
                            "valor_declarado": p._correios_declared_value(),
                        },
                    )
                    for p in pickings
                ],
                "remetente": sender.display_name if sender else "",
                "codigo_servico": carrier.correios_servico or "03220",
                "correios_formato": carrier.correios_formato or "2",
                "contratar_seguro": carrier.correios_declarar_valor,
                "validade": fields.Datetime.now() + timedelta(hours=72),
            }
        )
        return res

    def action_generate(self):
        self.ensure_one()
        if not self.line_ids:
            raise UserError(_("No pending Correios delivery to generate."))
        for line in self.line_ids:
            picking = line.picking_id
            picking.write(
                {
                    "correios_declarar_valor": self.contratar_seguro,
                    "correios_valor_declarado": (
                        line.valor_declarado if self.contratar_seguro else 0.0
                    ),
                    "correios_service_code": self.codigo_servico,
                    "correios_formato": self.correios_formato,
                    "correios_validade": self.validade,
                }
            )
            if not picking.carrier_tracking_ref:
                picking.send_to_shipper()
        return True


class CorreiosPrepostagemWizardLine(models.TransientModel):
    _name = "correios.prepostagem.wizard.line"
    _description = "Correios Pre-posting Delivery (value per volume)"

    wizard_id = fields.Many2one(
        comodel_name="correios.prepostagem.wizard",
        required=True,
        ondelete="cascade",
    )
    picking_id = fields.Many2one(
        comodel_name="stock.picking", string="Delivery", required=True
    )
    partner_id = fields.Many2one(
        related="picking_id.partner_id", string="Recipient", readonly=True
    )
    valor_declarado = fields.Float(string="Declared Value")
