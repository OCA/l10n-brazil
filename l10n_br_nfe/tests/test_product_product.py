# Copyright (C) 2026 - TODAY KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase


class TestProductMatchByGtin(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product_model = cls.env["product.product"]
        cls.product = cls.product_model.create(
            {"name": "Product of the stock", "barcode": "7891234567895"}
        )

    def _match(self, **tags):
        parent_dict = {
            "nfe40_xProd": "Name written by the supplier",
            "nfe40_cProd": "SUPPLIER-CODE-1",
            "nfe40_cEAN": "SEM GTIN",
            "nfe40_cEANTrib": "SEM GTIN",
        }
        parent_dict.update(tags)
        return self.product_model.match_or_create_m2o({}, parent_dict)

    def test_product_is_found_by_the_gtin_of_the_taxable_unit(self):
        self.assertEqual(self._match(nfe40_cEANTrib="7891234567895"), self.product.id)

    def test_product_is_found_by_the_gtin_of_the_commercial_unit(self):
        """The box is sold with its own GTIN (cEAN) and taxed by the unit one
        (cEANTrib), which is not the barcode registered in the stock."""
        self.assertEqual(
            self._match(nfe40_cEAN="7891234567895", nfe40_cEANTrib="17891234567892"),
            self.product.id,
        )

    def test_without_gtin_the_product_is_not_matched_by_barcode(self):
        self.assertNotEqual(self._match(), self.product.id)
