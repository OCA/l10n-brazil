# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests.common import TransactionCase


class TestTaxableUnit(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.unit = cls.env.ref("uom.product_uom_unit")
        cls.kg = cls.env.ref("uom.product_uom_kgm")
        cls.gram = cls.env.ref("uom.product_uom_gram")
        cls.meter = cls.env.ref("uom.product_uom_meter")
        cls.cfop_export = cls.env.ref("l10n_br_fiscal.cfop_7101")
        cls.cfop_linked = cls.env.ref("l10n_br_fiscal.cfop_5501")
        cls.cfop_internal = cls.env.ref("l10n_br_fiscal.cfop_5102")
        cls.ncm = cls.env["l10n_br_fiscal.ncm"].create(
            {"code": "9999.99.99", "name": "Test NCM", "uoe_id": cls.kg.id}
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Bag of 50 kg", "uom_id": cls.unit.id, "uoe_factor": 50.0}
        )

    def _line(self, cfop, **values):
        return self.env["l10n_br_fiscal.document.line"].new(
            dict(
                {
                    "product_id": self.product.id,
                    "uom_id": self.unit.id,
                    "ncm_id": self.ncm.id,
                    "cfop_id": cfop.id,
                    "quantity": 10,
                    "price_unit": 35.0,
                },
                **values,
            )
        )

    def assertTaxable(self, line, uom, quantity, price):
        self.assertEqual(line.uot_id, uom)
        self.assertAlmostEqual(line.fiscal_quantity, quantity)
        self.assertAlmostEqual(line.fiscal_price, price)

    def test_export_uses_the_export_unit_of_the_ncm(self):
        self.assertTaxable(self._line(self.cfop_export), self.kg, 500.0, 0.70)

    def test_cfop_linked_to_export(self):
        self.assertTaxable(self._line(self.cfop_linked), self.kg, 500.0, 0.70)

    def test_internal_operation_ignores_the_ncm(self):
        self.assertTaxable(self._line(self.cfop_internal), self.unit, 10.0, 35.0)

    def test_internal_operation_keeps_the_unit_of_the_product(self):
        self.product.write({"uot_id": self.meter.id, "uot_factor": 2.0})
        self.assertTaxable(self._line(self.cfop_internal), self.meter, 20.0, 17.5)

    def test_export_converts_units_of_the_same_category(self):
        self.product.write({"uom_id": self.gram.id, "uoe_factor": 1.0})
        line = self._line(
            self.cfop_export, uom_id=self.gram.id, quantity=2000, price_unit=0.01
        )
        self.assertTaxable(line, self.kg, 2.0, 10.0)

    def test_export_without_conversion_keeps_the_commercial_unit(self):
        self.product.uoe_factor = 1.0
        self.assertTaxable(self._line(self.cfop_export), self.unit, 10.0, 35.0)

    def test_a_later_cfop_change_keeps_the_unit_entered_by_hand(self):
        line = self._line(self.cfop_internal)
        line.uot_id = self.meter
        line.cfop_id = self.cfop_export
        self.assertEqual(line.uot_id, self.meter)
