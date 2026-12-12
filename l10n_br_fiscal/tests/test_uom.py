# Copyright (C) 2026 - TODAY KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import TransactionCase


class TestUomFiscalCode(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.uom_model = cls.env["uom.uom"]
        cls.sack = cls.uom_model.create(
            {
                "name": "Zz bag of 25 kg",
                "category_id": cls.env.ref("uom.product_uom_categ_kgm").id,
                "uom_type": "bigger",
                "factor_inv": 25.0,
                "code": "ZZB",
                "alias_ids": [(0, 0, {"code": "SACKX"})],
            }
        )

    def test_find_unit_by_fiscal_code(self):
        self.assertEqual(self.uom_model._match_by_fiscal_code("ZZB"), self.sack)

    def test_find_unit_by_alias_when_the_code_does_not_match(self):
        self.assertEqual(self.uom_model._match_by_fiscal_code("SACKX"), self.sack)
        self.assertEqual(self.uom_model._match_by_fiscal_code("", "SACKX"), self.sack)

    def test_unknown_or_empty_code_finds_no_unit(self):
        self.assertFalse(self.uom_model._match_by_fiscal_code("NOPE"))
        self.assertFalse(self.uom_model._match_by_fiscal_code(False))
        self.assertFalse(self.uom_model._match_by_fiscal_code())

    def test_import_wizard_uses_the_same_match(self):
        wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        self.assertEqual(wizard._match_uom_by_code("SACKX", "NOPE"), self.sack)
        self.assertFalse(wizard._match_uom_by_code(False))
