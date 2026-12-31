# Copyright (C) 2011  Renato Lima - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import fields, models
from odoo.tools import SQL

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    NFE_IND_PRES,
    NFE_IND_PRES_DEFAULT,
)

# fiscal dimensions of l10n_br_fiscal.report.mixin that need a join or another
# table than the order line, hence built from the TableSQL below
JOINED_DIMENSIONS = ("fiscal_operation_type", "cfop_destination", "partner_state_id")


class SaleReport(models.Model):
    _name = "sale.report"
    _inherit = ["sale.report", "l10n_br_fiscal.report.mixin"]

    ind_pres = fields.Selection(
        selection=NFE_IND_PRES,
        string="Buyer Presence",
        default=NFE_IND_PRES_DEFAULT,
    )

    total_with_taxes = fields.Float(
        string="Total with Taxes",
        digits="Account",
    )

    def _select_dict(self, table):
        """Add the Brazilian fiscal columns to the sales analysis.

        Odoo 20.0 builds the report with the TableSQL API: the fiscal
        dimensions and measures declared by ``l10n_br_fiscal.report.mixin``
        are selected through the columns of the order line table instead of
        the removed string SQL hooks (_select_additional_fields(), _from_sale()
        and _group_by_sale()) of 19.0.
        """
        columns = super()._select_dict(table)
        rate = SQL(
            "%s / %s",
            table.consolidation_rate,
            self._case_value_or_one(table.order_id.currency_rate),
        )
        columns["ind_pres"] = table.order_id.ind_pres
        # price_total is already the fiscal total (IPI, ST, freight, insurance
        # and other costs included) net of the withholdings
        columns["total_with_taxes"] = SQL(
            "SUM((%s + COALESCE(%s, 0)) * %s)",
            table.price_total,
            table.amount_tax_withholding,
            rate,
        )
        for fname in self._fiscal_report_dimensions("l", "partner"):
            if fname in JOINED_DIMENSIONS:
                continue
            columns[fname] = table[fname]
        columns["fiscal_operation_type"] = (
            table.fiscal_operation_id.fiscal_operation_type
        )
        columns["cfop_destination"] = table.cfop_id.destination
        columns["partner_state_id"] = table.order_id.partner_id.state_id
        for fname in self._fiscal_report_measures():
            columns[fname] = SQL("SUM(COALESCE(%s, 0) * %s)", table[fname], rate)
        return columns

    def _groupby_list(self, table):
        groupby_list = super()._groupby_list(table)
        groupby_list.append(table.order_id.ind_pres)
        for fname in self._fiscal_report_dimensions("l", "partner"):
            if fname in JOINED_DIMENSIONS:
                continue
            groupby_list.append(table[fname])
        groupby_list.extend(
            [
                table.fiscal_operation_id.fiscal_operation_type,
                table.cfop_id.destination,
                table.order_id.partner_id.state_id,
            ]
        )
        return groupby_list
