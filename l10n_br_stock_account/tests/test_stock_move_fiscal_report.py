# Copyright (C) 2026-Today - KMEE (<https://kmee.com.br>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from lxml import etree

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestStockMoveFiscalReport(TransactionCase):
    def test_search_view_filters(self):
        view = self.env.ref("l10n_br_stock_account.stock_move_fiscal_report_search")
        arch = self.env["stock.move"].get_views([(view.id, "search")])["views"][
            "search"
        ]["arch"]
        names = set(etree.fromstring(arch).xpath("//filter/@name"))
        self.assertTrue({"fiscal_out", "fiscal_cfop_internal"} <= names)
        self.assertIn("fiscal_groupby_cfop_id", names)
        # stock moves have no partner state nor electronic document situation
        self.assertNotIn("fiscal_groupby_partner_state_id", names)
        # related fields not stored are filters, never group bys
        self.assertNotIn("fiscal_groupby_cfop_destination", names)
        self.assertNotIn("fiscal_edoc_not_void", names)

    def test_group_by_cfop(self):
        """The sum of `icms_value` grouped by CFOP matches the one of the Moves.

        The Moves (Fiscal Operation, CFOP and ICMS value) are created by the
        test itself: without them the domain would pick only what already
        existed in the database, and the assertion would be empty when there
        is no demo data.
        """
        product = self.env["product.product"].create(
            {
                "name": "Test Product - Fiscal Report",
                "type": "consu",
                "is_storable": True,
            }
        )
        operation = self.env.ref("l10n_br_fiscal.fo_venda")
        base_vals = {
            "product_id": product.id,
            "product_uom": product.uom_id.id,
            "product_uom_qty": 1.0,
            "location_id": self.env.ref("stock.stock_location_stock").id,
            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
            "company_id": self.env.company.id,
        }
        icms_by_cfop = {"cfop_5102": 10.0, "cfop_5949": 25.0}
        moves = self.env["stock.move"]
        for cfop_xmlid, icms_value in icms_by_cfop.items():
            cfop = self.env.ref(f"l10n_br_fiscal.{cfop_xmlid}")
            move = self.env["stock.move"].create(
                dict(base_vals, name=f"Fiscal Report {cfop.code}")
            )
            # The Fiscal Operation first: it triggers the fiscal computes
            # which, if written in the same `write`, would overwrite the values
            # below.
            move.write({"fiscal_operation_id": operation.id})
            move.write(
                {"cfop_id": cfop.id, "icms_base": 100.0, "icms_value": icms_value}
            )
            moves |= move

        domain = [("fiscal_operation_id", "!=", False)]
        found = self.env["stock.move"].search(domain)
        self.assertTrue(moves <= found, "Test Moves should be in the domain.")
        groups = self.env["stock.move"].read_group(
            domain, ["icms_value:sum"], ["cfop_id"], lazy=False
        )
        # One group per CFOP, summing the Moves of that CFOP. The database may
        # have other Moves of the same CFOP (the demo data case), which is why
        # the expectation comes from the domain Moves and not from a literal
        # value.
        for cfop_xmlid, icms_value in icms_by_cfop.items():
            cfop = self.env.ref(f"l10n_br_fiscal.{cfop_xmlid}")
            group = [grp for grp in groups if grp["cfop_id"][0] == cfop.id]
            self.assertEqual(len(group), 1, "One group per CFOP expected.")
            moves_of_cfop = found.filtered(lambda mv, cfop=cfop: mv.cfop_id == cfop)
            self.assertAlmostEqual(
                group[0]["icms_value"],
                sum(moves_of_cfop.mapped("icms_value")),
                places=2,
                msg="Grouped ICMS Value must be the sum of the Moves of the CFOP.",
            )
            # The value informed by the test is inside the group
            self.assertGreaterEqual(group[0]["icms_value"], icms_value)
        # And the groups total is the total of the domain Moves
        self.assertAlmostEqual(
            sum(group["icms_value"] for group in groups),
            sum(found.mapped("icms_value")),
            places=2,
        )

    def test_get_view_cache_follows_company_country(self):
        """A foreign company must not get the cached Brazilian form view."""
        foreign = self.env["res.company"].create(
            {"name": "Foreign company", "country_id": self.env.ref("base.us").id}
        )
        brazilian = self.env["res.company"].create(
            {"name": "Brazilian company", "country_id": self.env.ref("base.br").id}
        )
        self.env.registry.clear_cache("templates")
        archs = [
            self.env["stock.picking"]
            .with_company(company)
            .get_view(view_type="form")["arch"]
            for company in (brazilian, foreign)
        ]
        self.assertIn('name="icms_cst_id"', archs[0])
        self.assertNotIn('name="icms_cst_id"', archs[1])
