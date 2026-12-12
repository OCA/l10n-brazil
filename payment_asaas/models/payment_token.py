# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import fields, models


class PaymentToken(models.Model):
    _inherit = "payment.token"

    asaas_customer_id = fields.Char(
        string="Asaas Customer",
        readonly=True,
        copy=False,
        help="The Asaas customer the card token belongs to: Asaas only accepts "
        "the token in payments of that customer.",
    )
