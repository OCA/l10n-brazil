# Copyright 2026 Abraão Gomes
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import fields, models


class BaseDocumentLayout(models.TransientModel):
    """The layout preview renders the report header and footer with this
    wizard standing for the company: give it the company fields and the
    report option helper read by the fiscal report templates."""

    _inherit = "base.document.layout"

    legal_name = fields.Char(related="company_id.legal_name")
    street = fields.Char(related="company_id.street")
    district = fields.Char(related="company_id.district")
    zip = fields.Char(related="company_id.zip")
    city_id = fields.Many2one(related="company_id.city_id")
    state_id = fields.Many2one(related="company_id.state_id")
    vat_formatted_cnpj = fields.Char(related="company_id.vat_formatted_cnpj")
    tax_framework = fields.Selection(related="company_id.tax_framework")
    report_tax_framework = fields.Boolean(related="company_id.report_tax_framework")

    def _get_report_option(self, option):
        self.ensure_one()
        return self.company_id._get_report_option(option)
