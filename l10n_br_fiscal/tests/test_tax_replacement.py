# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests.common import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestTaxReplacement(TransactionCase):
    def test_map_fiscal_taxes_replaced_tax(self):
        """The CBS goes from 0,9% to 10,4% in 2027, by the date of the document,
        for the classification and for the tax definitions."""
        cbs_2026 = self.env.ref("l10n_br_fiscal.tax_cbs_0_9")
        cbs_2027 = self.env.ref("l10n_br_fiscal.tax_cbs_10_4")
        operation_line = self.env.ref("l10n_br_fiscal.fo_venda_venda")
        operation_line.tax_classification_id = self.env.ref(
            "l10n_br_fiscal.tax_classification_000001"
        )
        definition = {
            "type_in_out": "out",
            "tax_group_id": cbs_2026.tax_group_id.id,
            "custom_tax": True,
            "tax_id": cbs_2026.id,
            "cst_id": cbs_2026.cst_out_id.id,
            "state": "approved",
        }
        for definitions in ([], [(0, 0, definition)]):
            operation_line.tax_definition_ids = definitions
            for date, expected in (
                # 31/12/2026 23:59:59 and 01/01/2027 00:00:00 in Brasilia
                ("2027-01-01 02:59:59", cbs_2026),
                ("2027-01-01 03:00:00", cbs_2027),
            ):
                result = operation_line.map_fiscal_taxes(
                    reference_date=fields.Datetime.to_datetime(date),
                    company=self.env.ref("l10n_br_base.empresa_lucro_presumido"),
                    partner=self.env.ref("l10n_br_base.res_partner_cliente1_sp"),
                    product=self.env.ref("product.product_product_6"),
                    nbs=self.env["l10n_br_fiscal.nbs"],
                    city_taxation_code=self.env["l10n_br_fiscal.city.taxation.code"],
                    national_taxation_code=self.env[
                        "l10n_br_fiscal.national.taxation.code"
                    ],
                    service_type=self.env["l10n_br_fiscal.service.type"],
                )
                self.assertEqual(result["taxes"]["cbs"], expected)

    def test_classification_taxes_replacement(self):
        """Every CBS 0,9% has its 10,4% with the same reduction and CST."""
        for tax in self.env["l10n_br_fiscal.tax"].search(
            [("tax_domain", "=", "cbs"), ("percent_amount", "=", 0.9)]
        ):
            new = tax.replaced_by_id
            self.assertEqual(new.percent_amount, 10.4, tax.name)
            self.assertEqual(new.percent_reduction, tax.percent_reduction)
            self.assertEqual(new.cst_out_id, tax.cst_out_id)

    def test_module_update_takes_over_user_tax(self):
        """A tax registered by the user does not block the one of the module."""
        user_tax = self.env.ref("l10n_br_fiscal.tax_cbs_10_4").copy(
            {"name": "CBS 99%", "percent_amount": 99}
        )
        values = {
            "name": "CBS 99%",
            "percent_amount": 99.0,
            "tax_group_id": user_tax.tax_group_id.id,
        }
        self.env["l10n_br_fiscal.tax"].with_context(
            install_module="l10n_br_fiscal"
        )._load_records([{"xml_id": "l10n_br_fiscal.tax_cbs_99", "values": values}])
        self.assertEqual(self.env.ref("l10n_br_fiscal.tax_cbs_99"), user_tax)

    def test_replacement_chain(self):
        """A rate for the next year only has to replace the one of this year."""
        cbs_2026 = self.env.ref("l10n_br_fiscal.tax_cbs_0_9")
        cbs_2027 = cbs_2026.replaced_by_id
        cbs_2028 = cbs_2027.copy({"name": "CBS 2028", "percent_amount": 11})
        cbs_2027.write({"replaced_by_id": cbs_2028.id, "replaced_on": "2028-01-01"})
        for date, expected in (
            ("2026-12-01", cbs_2026),
            ("2027-12-01", cbs_2027),
            ("2028-02-01", cbs_2028),
        ):
            self.assertEqual(cbs_2026._get_tax_at(date), expected)
            self.assertEqual(cbs_2028._get_tax_at(date), expected)

    def test_replacement_cycle(self):
        with self.assertRaises(ValidationError):
            self.env.ref("l10n_br_fiscal.tax_cbs_10_4").replaced_by_id = self.env.ref(
                "l10n_br_fiscal.tax_cbs_0_9"
            )
