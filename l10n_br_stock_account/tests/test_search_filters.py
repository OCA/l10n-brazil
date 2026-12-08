# Copyright (C) 2026-Today - KMEE (<https://kmee.com.br>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.tests.common_report_filters import (
    FiscalReportFiltersCase,
)


@tagged("post_install", "-at_install")
class TestSearchFilters(FiscalReportFiltersCase, TransactionCase):
    def test_picking_search_filters(self):
        self.assertFiscalFilters(
            "stock.picking",
            present=["fiscal_out", "fiscal_groupby_fiscal_operation_id"],
            absent=["fiscal_issuer_company", "fiscal_cfop_internal"],
        )
