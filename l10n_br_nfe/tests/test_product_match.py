# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase


class TestProductMatch(TransactionCase):
    """A product of an imported NF-e is found by either of its barcodes."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.box = cls.env["product.product"].create(
            {"name": "Box of 12 units", "barcode": "7891000100103"}
        )

    def _match(self, **parent_dict):
        parent_dict.setdefault("nfe40_cProd", "SUPPLIER-CODE-1")
        parent_dict.setdefault("nfe40_xProd", "A name no product has")
        return self.env["product.product"].match_or_create_m2o({}, parent_dict)

    def test_the_barcode_of_the_commercial_unit_finds_the_product(self):
        product_id = self._match(
            nfe40_cEAN="7891000100103", nfe40_cEANTrib="7891000100110"
        )
        self.assertEqual(product_id, self.box.id)

    def test_the_barcode_of_the_taxable_unit_still_finds_the_product(self):
        product_id = self._match(nfe40_cEAN="SEM GTIN", nfe40_cEANTrib="7891000100103")
        self.assertEqual(product_id, self.box.id)

    def test_without_gtin_nothing_is_matched_by_barcode(self):
        before = self.env["product.product"].search_count([])
        product_id = self._match(nfe40_cEAN="SEM GTIN", nfe40_cEANTrib="SEM GTIN")
        self.assertNotEqual(product_id, self.box.id)
        self.assertEqual(self.env["product.product"].search_count([]), before + 1)
