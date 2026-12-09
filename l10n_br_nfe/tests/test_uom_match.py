# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase


class TestUomMatch(TransactionCase):
    """An NF-e unit that is not in the chart stays empty."""

    def test_a_known_unit_code_is_reused(self):
        kg = self.env.ref("uom.product_uom_kgm")
        found = (
            self.env["uom.uom"]
            .with_context(spec_schema="nfe")
            .match_or_create_m2o({"code": "KG"}, {})
        )
        self.assertEqual(found, kg.id)

    def test_an_unknown_unit_code_stays_empty(self):
        uom = self.env["uom.uom"].with_context(
            spec_schema="nfe",
            spec_create_forbidden_models={"uom.uom": "skip"},
        )
        before = self.env["uom.uom"].search_count([])
        self.assertFalse(uom.match_or_create_m2o({"code": "SC"}, {}))
        self.assertEqual(self.env["uom.uom"].search_count([]), before)
