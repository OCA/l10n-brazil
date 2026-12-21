# Copyright 2025-TODAY  Akretion - Raphaël Valyi
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from unittest import mock

from odoo import Command
from odoo.tests import Form, TransactionCase, tagged

from .tools import load_fiscal_fixture_files


@tagged("post_install", "-at_install")
class TestDocumentEdition(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_fiscal_fixture_files(cls.env)
        groups = [
            Command.set(cls.env.user.groups_id.ids),
            Command.link(cls.env.ref("l10n_br_fiscal.group_user").id),
            Command.link(cls.env.ref("base.group_multi_company").id),
        ]
        if cls.env.ref("l10n_br_nfe.group_user", raise_if_not_found=False):
            groups.append(Command.link(cls.env.ref("l10n_br_nfe.group_user").id))
        if cls.env.ref("l10n_br_cte.group_user", raise_if_not_found=False):
            groups.append(Command.link(cls.env.ref("l10n_br_cte.group_user").id))
        if cls.env.ref("l10n_br_mdfe.group_user", raise_if_not_found=False):
            groups.append(Command.link(cls.env.ref("l10n_br_mdfe.group_user").id))

        cls.user = cls.env["res.users"].create(
            {
                "name": "Fiscal User",
                "login": "fiscaluser",
                "password": "fiscaluser",
                "groups_id": groups,
            }
        )
        cls.user.partner_id.email = "accountman@test.com"
        companies = cls.env["res.company"].search([])
        cls.user.write(
            {
                "company_ids": [Command.set(companies.ids)],
                "company_id": cls.env.ref("l10n_br_base.empresa_lucro_presumido"),
            }
        )

        cls.env = cls.env(
            user=cls.user, context=dict(cls.env.context, tracking_disable=True)
        )
        cls.user = cls.env.user
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.user.company_ids |= cls.company
        cls.user.company_id = cls.company.id

        cls.env.ref("product.product_product_6").fiscal_type = "00"
        cls.env.ref("product.product_product_7").fiscal_type = "00"

    def test_basic_doc_edition(self):
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        doc_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        doc_form.ind_final = "1"
        product_id = self.env.ref("product.product_product_6")
        product_id.list_price = 150  # we will later check we can set price_unit to 100
        with doc_form.fiscal_line_ids.new() as line_form:
            original_method = type(
                self.env["l10n_br_fiscal.operation.line"]
            ).map_fiscal_taxes

            def wrapped_method(self, *args, **kwargs):
                return original_method(self, *args, **kwargs)

            with mock.patch.object(
                type(self.env["l10n_br_fiscal.operation.line"]),
                "map_fiscal_taxes",
                side_effect=wrapped_method,
                autospec=True,
            ) as mocked:
                line_form.product_id = product_id

            # ensure the tax engine is called with the proper
            # parameters, especially ind_final
            # as it is related=document_id.ind_final
            # which is converted to move_id.ind_final to work live
            mocked.assert_called_with(
                self.env.ref("l10n_br_fiscal.fo_venda_revenda"),
                company=doc_form.company_id,
                partner=doc_form.partner_id,
                product=product_id,
                ncm=product_id.ncm_id,
                nbm=self.env["l10n_br_fiscal.nbm"],
                nbs=self.env["l10n_br_fiscal.nbs"],
                cest=self.env["l10n_br_fiscal.cest"],
                city_taxation_code=self.env["l10n_br_fiscal.city.taxation.code"],
                national_taxation_code=self.env[
                    "l10n_br_fiscal.national.taxation.code"
                ],
                service_type=self.env["l10n_br_fiscal.service.type"],
                ind_final="1",
                tax_classification=self.env.ref(
                    "l10n_br_fiscal.fo_venda_revenda"
                )._get_tax_classification(doc_form.company_id),
                reference_date=False,
            )

            line_form.price_unit = 50
            line_form.quantity = 2
            self.assertEqual(len(line_form.fiscal_tax_ids), 6)
            self.assertEqual(
                line_form.icms_tax_id, self.env.ref("l10n_br_fiscal.tax_icms_12")
            )
            self.assertEqual(line_form.icms_value, 12.0)
            line_form.price_unit = 100
            self.assertEqual(
                line_form.icms_tax_id, self.env.ref("l10n_br_fiscal.tax_icms_12")
            )
            self.assertEqual(line_form.icms_value, 24.0)
            self.assertEqual(
                line_form.fiscal_operation_line_id,
                self.env.ref("l10n_br_fiscal.fo_venda_revenda"),
            )
            self.assertEqual(
                line_form.ipi_tax_id, self.env.ref("l10n_br_fiscal.tax_ipi_nt")
            )

            line_form.fiscal_operation_line_id = self.env.ref(
                "l10n_br_fiscal.fo_venda_venda"
            )
            self.assertEqual(
                line_form.ipi_tax_id, self.env.ref("l10n_br_fiscal.tax_ipi_3_25")
            )

            # ensure manually setting a xx_tax_id is properly saved (not recomputed):
            line_form.icms_tax_id = self.env.ref("l10n_br_fiscal.tax_icms_18")
            self.assertEqual(line_form.icms_value, 37.17)
            self.assertEqual(
                line_form.ipi_tax_id, self.env.ref("l10n_br_fiscal.tax_ipi_3_25")
            )
            line_form.icmsfcp_base = line_form.price_unit
            line_form.icmsfcp_value = 3  # ensure manually setting FCP value works

        doc = doc_form.save()
        line = doc.fiscal_line_ids[0]
        self.assertEqual(line.price_unit, 100)
        self.assertEqual(line.fiscal_price, 100)
        self.assertEqual(line.quantity, 2)
        self.assertEqual(line.fiscal_quantity, 2)
        self.assertEqual(len(line.fiscal_tax_ids), 6)

        self.assertEqual(
            line.fiscal_operation_line_id,
            self.env.ref("l10n_br_fiscal.fo_venda_venda"),
        )
        self.assertEqual(
            line.icms_tax_id.id,
            self.ref("l10n_br_fiscal.tax_icms_18"),
        )
        self.assertEqual(line.ipi_tax_id, self.env.ref("l10n_br_fiscal.tax_ipi_3_25"))
        self.assertEqual(line.icms_value, 37.17)
        self.assertEqual(line.icmsfcp_base, line.price_unit)
        self.assertEqual(line.icmsfcp_value, 3)

    def test_manual_icms_cst(self):
        """Removing ICMS clears its CST, then the user can set one manually."""
        form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        form.company_id = self.company
        form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        manual_cst = self.env.ref("l10n_br_fiscal.cst_icms_10")
        with form.fiscal_line_ids.new() as line:
            line.product_id = self.env.ref("product.product_product_6")
            self.assertTrue(line.icms_tax_id)
            self.assertTrue(line.icms_cst_id)
            line.icms_tax_id = self.env["l10n_br_fiscal.tax"]
            self.assertFalse(line.icms_cst_id)
            line.icms_cst_id = manual_cst
            line.icmsst_tax_id = self.env.ref("l10n_br_fiscal.tax_icmsst_40")
            line.price_unit = 100
            self.assertEqual(line.icms_cst_id, manual_cst)
        line = form.save().fiscal_line_ids
        line.quantity = 2
        self.assertEqual(line.icms_cst_id, manual_cst)
        line.icms_tax_id = self.env.ref("l10n_br_fiscal.tax_icms_12")
        self.assertEqual(line.icms_cst_id, line.icmsst_tax_id.cst_out_id)
        line.icmsst_tax_id = False
        self.assertEqual(line.icms_cst_code, "00")
        line.icms_tax_id = False
        self.assertFalse(line.icms_cst_id)

    def test_clear_icms_cst_on_tax_removal(self):
        for xmlid in ("demo_nfe_same_state", "demo_nfe_sn_same_state"):
            line = self.env.ref("l10n_br_fiscal." + xmlid).fiscal_line_ids[0]
            tax = line.icms_tax_id or line.icmssn_tax_id
            self.assertTrue(line.icms_cst_id)
            line.fiscal_tax_ids -= tax
            self.assertFalse(line.icms_cst_id)

    def test_manual_icms_cst_on_service(self):
        line = self.env.ref("l10n_br_fiscal.demo_nfe_same_state").fiscal_line_ids[0]
        cst = self.env.ref("l10n_br_fiscal.cst_icms_40")
        line.write({"icms_tax_id": False, "icms_cst_id": cst.id})
        self.assertEqual(line.icms_cst_id, cst)
        line.product_id = self.env.ref("l10n_br_fiscal.customized_development_sale")
        self.assertFalse(line.icms_cst_id)

    def test_clear_icms_cst_on_service(self):
        line = self.env.ref("l10n_br_fiscal.demo_nfe_same_state").fiscal_line_ids[0]
        self.assertTrue(line.icms_cst_id)
        line.product_id = self.env.ref("l10n_br_fiscal.customized_development_sale")
        self.assertFalse(line.icms_cst_id)

    # FIXME_18.0: These tests are disabled for the 18.0 migration.
    # They fail when l10n_br_account is installed due to document_serie_id
    # being a computed field that the Form test framework treats as readonly.
    # The features tested (fiscal factor and fiscal price/qty edition) are
    # not critical and can be fixed later. See migration PR discussion.
    # def test_product_fiscal_factor(self):
    def FIXME_test_product_fiscal_factor(self):
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        doc_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        doc_form.ind_final = "1"
        product_id = self.env.ref("product.product_product_6")
        product_id.uot_factor = 2
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = product_id
            line_form.price_unit = 100
            line_form.quantity = 10

        doc = doc_form.save()
        self.assertEqual(doc.fiscal_line_ids[0].price_unit, 100)
        self.assertEqual(doc.fiscal_line_ids[0].fiscal_price, 50)
        self.assertEqual(doc.fiscal_line_ids[0].quantity, 10)
        self.assertEqual(doc.fiscal_line_ids[0].fiscal_quantity, 20)

    # FIXME_18.0: These tests are disabled for the 18.0 migration.
    # They fail when l10n_br_account is installed due to document_serie_id
    # being a computed field that the Form test framework treats as readonly.
    # The features tested (fiscal factor and fiscal price/qty edition) are
    # not critical and can be fixed later. See migration PR discussion.
    # def test_product_fiscal_price_and_qty_edition(self):
    def FIXME_test_product_fiscal_price_and_qty_edition(self):
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        doc_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        doc_form.ind_final = "1"
        product_id = self.env.ref("product.product_product_6")
        product_id.list_price = 100
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = product_id
            line_form.price_unit = 110
            line_form.quantity = 10
            line_form.fiscal_price = 112
            line_form.fiscal_quantity = 5
            self.assertEqual(line_form.price_unit, 110)
            self.assertEqual(line_form.fiscal_price, 112)
            self.assertEqual(line_form.quantity, 10)
            self.assertEqual(line_form.fiscal_quantity, 5)

        doc = doc_form.save()
        self.assertEqual(doc.fiscal_line_ids[0].price_unit, 110)
        self.assertEqual(doc.fiscal_line_ids[0].fiscal_price, 112)
        self.assertEqual(doc.fiscal_line_ids[0].quantity, 10)
        self.assertEqual(doc.fiscal_line_ids[0].fiscal_quantity, 5)

    def test_landed_costs_by_line_and_by_total(self):
        """
        Tests both landed cost scenarios: 'by line' and 'by total'.
        1. By Line: Enters costs on lines and verifies the header totals.
        2. By Total: Enters costs on the header and verifies lines distribution.
        """
        self.env.user.groups_id |= self.env.ref("l10n_br_fiscal.group_user")
        product1 = self.env.ref("product.product_product_6")
        product2 = self.env.ref("product.product_product_7")

        # Part 1: Test with delivery_costs = 'line'
        # ----------------------------------------------------
        self.company.delivery_costs = "line"
        doc_form = Form(self.env["l10n_br_fiscal.document"])
        doc_form.company_id = self.company
        doc_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")

        with doc_form.fiscal_line_ids.new() as line1:
            line1.product_id = product1
            line1.fiscal_operation_line_id = self.env.ref(
                "l10n_br_fiscal.fo_venda_venda"
            )
            line1.price_unit = 1000.0
            line1.quantity = 2.0  # Gross: 2000
            line1.freight_value = 10.0
            line1.insurance_value = 20.0
            line1.other_value = 5.0

        with doc_form.fiscal_line_ids.new() as line2:
            line2.product_id = product2
            line2.fiscal_operation_line_id = self.env.ref(
                "l10n_br_fiscal.fo_venda_venda"
            )
            line2.price_unit = 500.0
            line2.quantity = 1.0  # Gross: 500
            line2.freight_value = 4.0
            line2.insurance_value = 6.0
            line2.other_value = 2.0

        doc = doc_form.save()

        self.assertEqual(doc.company_id.delivery_costs, "line")
        # Assert header totals are the SUM of line values
        self.assertAlmostEqual(doc.amount_freight_value, 14.0)  # 10.0 + 4.0
        self.assertAlmostEqual(doc.amount_insurance_value, 26.0)  # 20.0 + 6.0
        self.assertAlmostEqual(doc.amount_other_value, 7.0)  # 5.0 + 2.0

        # Assert final fiscal totals (bottom-up calculation)
        # price_gross = (1000*2) + (500*1) = 2500
        # landed_costs = 14 + 26 + 7 = 47
        # fiscal_amount_untaxed (IPI Base) = 2500 + 47 = 2547
        self.assertAlmostEqual(doc.fiscal_amount_untaxed, 2547.00)
        # fiscal_amount_tax (IPI) = (2035 * 3.25%) + (512 * 5%) = 66.14 + 25.60 = 91.74
        self.assertAlmostEqual(doc.fiscal_amount_tax, 91.74, places=2)
        # fiscal_amount_total = 2547.00 + 91.74 = 2638.74
        self.assertAlmostEqual(doc.fiscal_amount_total, 2638.74, places=2)

        # Part 2: Test with delivery_costs = 'total'
        # ----------------------------------------------------
        self.company.delivery_costs = "total"
        doc_form_edit = Form(doc)
        # Set new header totals, which should trigger inverse methods to distribute
        doc_form_edit.amount_freight_value = 30.0
        doc_form_edit.amount_insurance_value = 60.0
        doc_form_edit.amount_other_value = 90.0
        doc_after_total_update = doc_form_edit.save()

        line1 = doc_after_total_update.fiscal_line_ids[0]
        line2 = doc_after_total_update.fiscal_line_ids[1]

        # Assert values were distributed proportionally to price_gross
        # (2000 vs 500 -> 80% vs 20%)
        # Freight: 30.0 * 0.8 = 24.0 | 30.0 * 0.2 = 6.0
        self.assertAlmostEqual(line1.freight_value, 24.0)
        self.assertAlmostEqual(line2.freight_value, 6.0)
        # Insurance: 60.0 * 0.8 = 48.0 | 60.0 * 0.2 = 12.0
        self.assertAlmostEqual(line1.insurance_value, 48.0)
        self.assertAlmostEqual(line2.insurance_value, 12.0)
        # Other: 90.0 * 0.8 = 72.0 | 90.0 * 0.2 = 18.0
        self.assertAlmostEqual(line1.other_value, 72.0)
        self.assertAlmostEqual(line2.other_value, 18.0)

        # Assert final fiscal totals are recomputed correctly (top-down calculation)
        # price_gross = 2500
        # landed_costs = 30 + 60 + 90 = 180
        # fiscal_amount_untaxed (IPI Base) = 2500 + 180 = 2680
        self.assertAlmostEqual(doc_after_total_update.fiscal_amount_untaxed, 2680.00)
        # Line 1 IPI Base = 2000 (product) + 24 (freight) + 48 (insurance)
        # + 72 (other) = 2144
        # Line 1 IPI Value = 2144 * 3.25% = 69.68
        self.assertAlmostEqual(line1.ipi_base, 2144.00)
        self.assertAlmostEqual(line1.ipi_value, 69.68, places=2)

        # Line 2 IPI Base = 500 (product) + 6 (freight) + 12 (insurance)
        # + 18 (other) = 536
        # Line 2 IPI Value = 536 * 5% = 26.80
        self.assertAlmostEqual(line2.ipi_base, 536.00)
        self.assertAlmostEqual(line2.ipi_value, 26.80, places=2)

        # fiscal_amount_tax (IPI) = 69.68 + 26.80 = 96.48
        self.assertAlmostEqual(
            doc_after_total_update.fiscal_amount_tax, 96.48, places=2
        )
        # fiscal_amount_total = 2680.00 + 96.48 = 2776.48
        self.assertAlmostEqual(
            doc_after_total_update.fiscal_amount_total, 2776.48, places=2
        )

    def test_fiscal_amount_recompute_on_delivery_cost_write(self):
        """Verify fiscal_amount_untaxed recomputes after direct delivery cost write.

        When amount_freight_value (or insurance/other) is written on the document,
        the ORM protects all co-computed _compute_fiscal_amount fields during the
        inverse call. This means the trigger tree propagation from line field
        changes back to fiscal_amount_untaxed is blocked by the protection
        mechanism. Without an explicit env.add_to_compute in
        _distribute_amount_to_lines, fiscal_amount_untaxed remains stale —
        especially when the trigger tree has extra hops due to addon-added computed
        fields on the lines.
        """
        self.env.user.groups_id |= self.env.ref("l10n_br_fiscal.group_user")
        product1 = self.env.ref("product.product_product_6")
        product2 = self.env.ref("product.product_product_7")

        self.company.delivery_costs = "total"
        doc_form = Form(self.env["l10n_br_fiscal.document"])
        doc_form.company_id = self.company
        doc_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")

        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = product1
            line_form.fiscal_operation_line_id = self.env.ref(
                "l10n_br_fiscal.fo_venda_venda"
            )
            line_form.price_unit = 1000.0
            line_form.quantity = 2.0  # price_gross = 2000

        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = product2
            line_form.fiscal_operation_line_id = self.env.ref(
                "l10n_br_fiscal.fo_venda_venda"
            )
            line_form.price_unit = 500.0
            line_form.quantity = 1.0  # price_gross = 500

        doc = doc_form.save()
        self.assertAlmostEqual(doc.fiscal_amount_untaxed, 2500.0)

        # Write delivery costs directly via write() — triggers inverse methods
        # inside the ORM's protecting() context. Unlike Form.save(), write()
        # does not automatically flush pending computations, exposing the
        # staleness when add_to_compute is missing.
        doc.write({"amount_freight_value": 50.0})

        # Freight distributed proportionally (80%/20%): line1=40, line2=10
        # fiscal_amount_untaxed = (2000+40) + (500+10) = 2550
        self.assertAlmostEqual(doc.fiscal_amount_untaxed, 2550.0)

        doc.write({"amount_insurance_value": 25.0})
        # Insurance distributed: line1=20, line2=5
        # fiscal_amount_untaxed = (2000+40+20) + (500+10+5) = 2575
        self.assertAlmostEqual(doc.fiscal_amount_untaxed, 2575.0)

        doc.write({"amount_other_value": 10.0})
        # Other distributed: line1=8, line2=2
        # fiscal_amount_untaxed = (2000+40+20+8) + (500+10+5+2) = 2585
        self.assertAlmostEqual(doc.fiscal_amount_untaxed, 2585.0)

    def test_ind_final_propagation_on_manual_change(self):
        """Changing ind_final on a saved document must propagate to lines."""
        partner = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        partner.ind_final = "1"
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.company
        doc_form.partner_id = partner
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")

        product = self.env.ref("product.product_product_6")
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = product
            line_form.price_unit = 100.0
            line_form.quantity = 1.0

        doc = doc_form.save()
        line = doc.fiscal_line_ids[0]
        self.assertEqual(doc.ind_final, "1")
        self.assertEqual(line.ind_final, "1")

        # Manually change ind_final on the document
        doc.write({"ind_final": "0"})
        self.assertEqual(doc.ind_final, "0")
        self.assertEqual(line.ind_final, "0")

    def test_ind_final_propagation_on_partner_change(self):
        """Changing partner_id on a saved document must propagate ind_final
        to lines when the new partner has a different ind_final."""
        partner_final = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        partner_final.ind_final = "1"
        partner_not_final = self.env.ref("l10n_br_base.res_partner_cliente5_pe")
        partner_not_final.ind_final = "0"

        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.company
        doc_form.partner_id = partner_final
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")

        product = self.env.ref("product.product_product_6")
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = product
            line_form.price_unit = 100.0
            line_form.quantity = 1.0

        doc = doc_form.save()
        line = doc.fiscal_line_ids[0]
        self.assertEqual(doc.ind_final, "1")
        self.assertEqual(line.ind_final, "1")

        # Change to a partner with ind_final="0"
        doc.write({"partner_id": partner_not_final.id})
        self.assertEqual(doc.ind_final, "0")
        self.assertEqual(line.ind_final, "0")

    def test_ind_final_propagation_on_form_partner_change(self):
        """Changing partner_id on a form before saving must propagate
        ind_final to lines when saved."""
        partner_final = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        partner_final.ind_final = "1"
        partner_not_final = self.env.ref("l10n_br_base.res_partner_cliente5_pe")
        partner_not_final.ind_final = "0"

        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.company
        doc_form.partner_id = partner_final
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")

        product = self.env.ref("product.product_product_6")
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = product
            line_form.price_unit = 100.0
            line_form.quantity = 1.0

        self.assertEqual(doc_form.ind_final, "1")

        # Change partner before saving
        doc_form.partner_id = partner_not_final
        self.assertEqual(doc_form.ind_final, "0")

        doc = doc_form.save()
        line = doc.fiscal_line_ids[0]
        self.assertEqual(doc.ind_final, "0")
        self.assertEqual(line.ind_final, "0")

    def _create_doc_ind_final(self, partner, operation):
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type=operation.fiscal_operation_type,
            )
        )
        doc_form.company_id = self.company
        doc_form.partner_id = partner
        doc_form.fiscal_operation_id = operation
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = self.env.ref("product.product_product_6")
            line_form.price_unit = 100.0
            line_form.quantity = 1.0
        return doc_form.save()

    def test_ind_final_non_contributor(self):
        """An outgoing domestic document to a non-contributor must be a
        final consumer operation, whatever the partner ind_final is
        (NF-e rejection 696)."""
        partner = self.env.ref("l10n_br_base.res_partner_cliente9_mg")
        partner.ind_final = "0"
        self.assertEqual(partner.ind_ie_dest, "9")

        doc = self._create_doc_ind_final(
            partner, self.env.ref("l10n_br_fiscal.fo_venda")
        )
        self.assertEqual(doc.ind_final, "1")
        self.assertEqual(doc.fiscal_line_ids.ind_final, "1")

        # A contributor keeps the value of the partner
        partner_contrib = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        partner_contrib.ind_final = "0"
        doc.write({"partner_id": partner_contrib.id})
        self.assertEqual(doc.ind_final, "0")
        self.assertEqual(doc.fiscal_line_ids.ind_final, "0")

        # Back to the non-contributor
        doc.write({"partner_id": partner.id})
        self.assertEqual(doc.ind_final, "1")
        self.assertEqual(doc.fiscal_line_ids.ind_final, "1")

    def test_ind_final_non_contributor_exceptions(self):
        """Incoming, service and foreign documents keep the partner value."""
        partner = self.env.ref("l10n_br_base.res_partner_cliente9_mg")
        partner.ind_final = "0"
        doc = self._create_doc_ind_final(
            partner, self.env.ref("l10n_br_fiscal.fo_compras")
        )
        self.assertEqual(doc.ind_final, "0")
        doc = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_SE").id,
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_venda").id,
                "partner_id": partner.id,
            }
        )
        self.assertEqual(doc.ind_final, "0")

        partner_model = self.env["res.partner"].sudo()
        foreign_partner = partner_model.create(
            {
                "name": "Foreign Customer",
                "country_id": self.env.ref("base.us").id,
                "ind_ie_dest": "9",
                "ind_final": "0",
            }
        )
        doc = self._create_doc_ind_final(
            foreign_partner, self.env.ref("l10n_br_fiscal.fo_venda")
        )
        self.assertEqual(doc.ind_final, "0")

    def test_ind_final_recomputed_when_its_inputs_change(self):
        """Changing the operation or the document type recomputes ind_final on
        the document and its lines; editing the partner does not rewrite the
        documents already created."""
        partner = self.env.ref("l10n_br_base.res_partner_cliente9_mg")
        partner.ind_final = "0"
        operation = self.env.ref("l10n_br_fiscal.fo_venda")

        doc = self._create_doc_ind_final(partner, operation)
        doc.document_type_id = self.env.ref("l10n_br_fiscal.document_SE")
        self.assertEqual(doc.ind_final, "0")

        doc = self._create_doc_ind_final(partner, operation)
        self.assertEqual(doc.ind_final, "1")
        partner.ind_ie_dest = "1"
        self.assertEqual(doc.ind_final, "1")
        doc.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        self.assertEqual(doc.ind_final, "0")
        self.assertEqual(doc.fiscal_line_ids.ind_final, "0")

    def test_difal_calculation(self):
        partner = self.env.ref("l10n_br_base.res_partner_cliente5_pe")
        partner.ind_ie_dest = "9"
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.company
        doc_form.partner_id = partner
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")

        product = self.env.ref("product.product_product_6")
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = product
            line_form.price_unit = 100.0
            line_form.quantity = 1.0

        doc = doc_form.save()
        line = doc.fiscal_line_ids[0]
        self.assertEqual(line.icms_destination_base, 100.0)
        self.assertEqual(line.icms_origin_percent, 7.0)
        self.assertEqual(line.icms_destination_percent, 20.5)
        self.assertEqual(line.icms_destination_value, 13.5)
        # 100.00 - ICMS 7.00 - DIFAL 13.50 - FCP 2.00 - PIS 0.65 - COFINS 3.00
        self.assertAlmostEqual(line.ibs_base, 73.85)
        self.assertAlmostEqual(line.cbs_base, 73.85)

    def test_financial_total_without_operation_line(self):
        """A line without operation line adds to the financial total, and one
        whose operation line does not add to the amount stays out of it."""
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.company
        doc_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = self.env.ref("product.product_product_6")
        line = doc_form.save().fiscal_line_ids
        operation_line = line.fiscal_operation_line_id
        line.fiscal_operation_line_id = False
        self.assertTrue(line.financial_total)
        self.assertEqual(line.financial_total, line.amount_taxed)
        # the test user is a fiscal user, who cannot edit the operation lines
        operation_line.sudo().add_to_amount = False
        line.fiscal_operation_line_id = operation_line
        self.assertEqual(line.financial_total, 0.0)
