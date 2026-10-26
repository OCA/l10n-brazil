# Copyright (C) 2026-Today - KMEE (<https://kmee.com.br>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models


class PosOrderReport(models.Model):
    _name = "report.pos.order"
    _inherit = ["report.pos.order", "l10n_br_fiscal.report.mixin"]

    def _select(self):
        # Unlike the 16.0 report, the 18.0 view has one row per order line
        # and no GROUP BY, so the fiscal values go in plain (no SUM, no
        # currency factor).
        res = self._fiscal_report_select("l", "fiscal_report_partner", aggregate=False)
        return super()._select() + "".join(
            f", {expr} AS {fname}" for fname, expr in res.items()
        )

    def _from(self):
        return (
            super()._from()
            + """
            LEFT JOIN res_partner fiscal_report_partner
                ON fiscal_report_partner.id = s.partner_id
            """
            + self._fiscal_report_from("l")
        )
