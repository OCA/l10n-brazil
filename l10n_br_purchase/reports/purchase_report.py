# Copyright (C) 2020 - TODAY Renato Lima - Akretion
# Copyright (C) 2021 - TODAY Magno Costa - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import fields, models
from odoo.tools import SQL

# fiscal dimensions of l10n_br_fiscal.report.mixin read from columns of the
# purchase order line table (the joined ones are added separately below)
FISCAL_DIMENSIONS = (
    "fiscal_operation_id",
    "fiscal_operation_line_id",
    "cfop_id",
    "ncm_id",
    "nbm_id",
    "cest_id",
    "nbs_id",
    "fiscal_type",
    "fiscal_genre_id",
    "service_type_id",
    "icms_cst_id",
    "icms_origin",
    "ind_final",
    "tax_icms_or_issqn",
    "tax_classification_id",
)


class PurchaseReport(models.Model):
    _name = "purchase.report"
    _inherit = ["purchase.report", "l10n_br_fiscal.report.mixin"]

    total_with_taxes = fields.Float(
        string="Total with Taxes",
        digits="Account",
    )

    def _fiscal_report_factor(self, table):
        """Same currency conversion the core applies to price_total."""
        order_rate = SQL(
            "CASE COALESCE(%s, 0) WHEN 0 THEN 1.0 ELSE %s END",
            table.order_id.currency_rate,
            table.order_id.currency_rate,
        )
        return SQL("%s / %s", table.consolidation_rate, order_rate)

    def _select_list(self, table):
        """Add the Brazilian fiscal columns to the purchase analysis.

        Odoo 20.0 builds the report with the TableSQL API: the fiscal
        dimensions and measures declared by ``l10n_br_fiscal.report.mixin``
        are selected through the columns of the order line table instead of
        the removed string SQL hooks (_select(), _from() and _group_by()) of
        19.0.
        """
        factor = self._fiscal_report_factor(table)
        columns = {fname: table[fname] for fname in FISCAL_DIMENSIONS}
        columns["fiscal_operation_type"] = (
            table.fiscal_operation_id.fiscal_operation_type
        )
        columns["cfop_destination"] = table.cfop_id.destination
        columns["partner_state_id"] = table.order_id.partner_id.state_id
        # price_total is already the fiscal total (IPI, ST, freight, insurance
        # and other costs included) net of the withholdings
        columns["total_with_taxes"] = SQL(
            "SUM((COALESCE(%s, 0) + COALESCE(%s, 0)) * %s)",
            table.price_total,
            table.amount_tax_withholding,
            factor,
        )
        for fname in self._fiscal_report_measures():
            columns[fname] = SQL(
                "SUM(COALESCE(%s, 0) * %s)",
                table[fname],
                factor,
            )
        return super()._select_list(table) + [
            SQL("%s AS %s", expr, SQL.identifier(fname))
            for fname, expr in columns.items()
        ]

    def _groupby_list(self, table):
        groupby_list = super()._groupby_list(table)
        # multi-company consolidation needs the joined rate in the GROUP BY,
        # as core sale.report does (a constant 1 must not be grouped, it
        # would be read as the column position)
        if table.consolidation_rate != SQL("1"):
            groupby_list.append(table.consolidation_rate)
        for fname in FISCAL_DIMENSIONS:
            groupby_list.append(table[fname])
        groupby_list.extend(
            [
                table.fiscal_operation_id.fiscal_operation_type,
                table.cfop_id.destination,
                table.order_id.partner_id.state_id,
            ]
        )
        return groupby_list
