# Copyright 2019 Akretion - Renato Lima <renato.lima@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import Command
from odoo.tests import TransactionCase, tagged

from ..constants.fiscal import FINAL_CUSTOMER_NO, FINAL_CUSTOMER_YES, TAX_DOMAIN_ICMS


@tagged("post_install", "-at_install")
@tagged("icms")
class TestICMSRegulation(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.company = cls.env.ref("base.main_company")
        cls.product = cls.env.ref("product.product_product_1")
        cls.nbm = cls.env["l10n_br_fiscal.nbm"]
        cls.icms_regulation = cls.env.ref("l10n_br_fiscal.tax_icms_regulation")

        cls.sc_state_id = cls.env.ref("base.state_br_sc")
        cls.sp_state_id = cls.env.ref("base.state_br_sp")
        cls.go_state_id = cls.env.ref("base.state_br_go")
        cls.compra_operation_line_id = cls.env.ref(
            "l10n_br_fiscal.fo_compras_compras_comercializacao"
        )
        cls.devolucao_venda_operation_line_id = cls.env.ref(
            "l10n_br_fiscal.fo_devolucao_venda_devolucao_venda"
        )
        cls.venda_operation_line_id = cls.env.ref("l10n_br_fiscal.fo_venda_venda")
        cls.ncm_48191000_id = cls.env.ref("l10n_br_fiscal.ncm_48191000")
        cls.ncm_energia_id = cls.env.ref("l10n_br_fiscal.ncm_27160000")
        # Dedicated NCM (not used by demo data) so a tax definition can be
        # attached to it in the tests below without impacting other tests.
        cls.ncm_test_id = cls.env["l10n_br_fiscal.ncm"].create(
            {"code": "9999.99.99", "name": "NCM Teste ind_final"}
        )

    def test_icms_sc_sc_ind_final_yes_default(self):
        tax_icms = self.find_icms_tax(
            in_state_id=self.sc_state_id,
            out_state_id=self.sc_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_YES,
        )
        self.assertEqual(tax_icms.percent_amount, 17.00)

    def test_icms_sc_sc_ind_final_no_default(self):
        tax_icms = self.find_icms_tax(
            in_state_id=self.sc_state_id,
            out_state_id=self.sc_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
        )
        self.assertEqual(tax_icms.percent_amount, 12.00)

    def test_icms_sc_sc_ind_final_yes_ncm_energia(self):
        tax_icms = self.find_icms_tax(
            in_state_id=self.sc_state_id,
            out_state_id=self.sc_state_id,
            ncm_id=self.ncm_energia_id,
            ind_final=FINAL_CUSTOMER_YES,
        )
        self.assertEqual(tax_icms.percent_amount, 25.00)

    def test_icms_sc_sp_ind_final_yes_default(self):
        tax_icms = self.find_icms_tax(
            in_state_id=self.sc_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_YES,
        )
        self.assertEqual(tax_icms.percent_amount, 12.00)

    def _create_ncm_specific_ind_final_yes_definition(self):
        """Create a tax definition restricted to a specific NCM that only
        applies to final consumer operations (ind_final = Yes), while the
        generic SC -> SC tax definitions (ind_final Yes = 17%, No = 12%)
        remain available for every other NCM.

        This reproduces the scenario fixed by commit a6a586bac5: before the
        fix, ``_build_map_tax_def_domain`` did not filter by ``ind_final``,
        so this NCM-specific definition was returned by the domain search
        for *any* ``ind_final`` value. Since it only matches
        ``ind_final = Yes``, requesting the tax for ``ind_final = No``
        ended up with an empty result instead of falling back to the
        generic 12% definition.
        """
        return self.env["l10n_br_fiscal.tax.definition"].create(
            {
                "icms_regulation_id": self.icms_regulation.id,
                "state_from_id": self.sc_state_id.id,
                "state_to_ids": [Command.set([self.sc_state_id.id])],
                "ncm_ids": [Command.set([self.ncm_test_id.id])],
                "ind_final": FINAL_CUSTOMER_YES,
                "is_taxed": True,
                "is_debit_credit": True,
                "custom_tax": True,
                "tax_id": self.env.ref("l10n_br_fiscal.tax_icms_18").id,
                "cst_id": self.env.ref("l10n_br_fiscal.cst_icms_00").id,
                "tax_group_id": self.env.ref("l10n_br_fiscal.tax_group_icms").id,
                "state": "approved",
            }
        )

    def test_icms_sc_sc_ind_final_yes_ncm_specific(self):
        self._create_ncm_specific_ind_final_yes_definition()
        tax_icms = self.find_icms_tax(
            in_state_id=self.sc_state_id,
            out_state_id=self.sc_state_id,
            ncm_id=self.ncm_test_id,
            ind_final=FINAL_CUSTOMER_YES,
        )
        self.assertEqual(tax_icms.percent_amount, 18.00)

    def test_icms_sc_sc_ind_final_no_ncm_specific_fallback_to_generic(self):
        self._create_ncm_specific_ind_final_yes_definition()
        tax_icms = self.find_icms_tax(
            in_state_id=self.sc_state_id,
            out_state_id=self.sc_state_id,
            ncm_id=self.ncm_test_id,
            ind_final=FINAL_CUSTOMER_NO,
        )
        self.assertEqual(tax_icms.percent_amount, 12.00)

    def test_map_tax_def_icmsst_true(self):
        self.company.state_id = self.sp_state_id
        self.partner.state_id = self.sp_state_id
        self.product.cest_id = self.env.ref("l10n_br_fiscal.cest_2112300")

        tax_definitions = self.icms_regulation._map_tax_def_icmsst(
            company=self.company,
            partner=self.partner,
            product=self.product,
            ncm=self.product.ncm_id,
            nbm=self.product.nbm_id,
            cest=self.product.cest_id,
        )
        self.assertTrue(tax_definitions)

    def test_map_tax_def_icmsst_false(self):
        self.company.state_id = self.sp_state_id
        self.partner.state_id = self.sp_state_id
        self.product.cest_id = False
        self.product.ncm_id = self.ncm_48191000_id

        tax_definitions = self.icms_regulation._map_tax_def_icmsst(
            company=self.company,
            partner=self.partner,
            product=self.product,
            ncm=self.product.ncm_id,
            nbm=self.product.nbm_id,
            cest=self.product.cest_id,
        )
        self.assertFalse(tax_definitions)

    def test_icms_sale_sp_to_go_is_7(self):
        """Sale from SP to GO: the SP -> GO rate (Senate Resolution 22/1989)."""
        tax_icms = self.find_icms_tax(
            in_state_id=self.go_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
        )
        self.assertEqual(tax_icms.percent_amount, 7.00)

    def test_icms_purchase_go_to_sp_is_12(self):
        """Purchase by a SP company from a GO supplier: the GO -> SP rate."""
        tax_icms = self.find_icms_tax(
            in_state_id=self.go_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
            operation_line=self.compra_operation_line_id,
        )
        self.assertEqual(tax_icms.percent_amount, 12.00)

    def test_icms_purchase_sp_to_sp_is_internal(self):
        """Purchase inside SP keeps the internal rate."""
        tax_icms = self.find_icms_tax(
            in_state_id=self.sp_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
            operation_line=self.compra_operation_line_id,
        )
        # The lookup may return more than one ICMS tax for SP -> SP, so compare
        # with the sale (same states, so direction does not matter) instead of
        # reading a single record.
        sale_tax_icms = self.find_icms_tax(
            in_state_id=self.sp_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
        )
        self.assertIn(18.00, tax_icms.mapped("percent_amount"))
        self.assertEqual(tax_icms, sale_tax_icms)

    def test_icms_sale_return_keeps_sale_direction(self):
        """The return of a SP -> GO sale keeps the 7% of the original sale."""
        tax_icms = self.find_icms_tax(
            in_state_id=self.go_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
            operation_line=self.devolucao_venda_operation_line_id,
        )
        self.assertEqual(tax_icms.percent_amount, 7.00)

    def test_icms_purchase_return_keeps_purchase_direction(self):
        """The return of a GO -> SP purchase keeps the 12% of the purchase."""
        tax_icms = self.find_icms_tax(
            in_state_id=self.go_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
            operation_line=self.env.ref(
                "l10n_br_fiscal.fo_devolucao_compras_devolucao_compras"
            ),
        )
        self.assertEqual(tax_icms.percent_amount, 12.00)

    def test_icms_purchase_imported_go_to_sp_is_4(self):
        """Interstate purchase of an imported product: 4% (Senate Res. 13/2012)."""
        self.product.icms_origin = "1"
        tax_icms = self.find_icms_tax(
            in_state_id=self.go_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
            operation_line=self.compra_operation_line_id,
        )
        self.assertEqual(tax_icms.percent_amount, 4.00)

    def _find_return_in_icms_tax(self, icms_origin, in_state_id):
        """Return the ICMS of a "return in" entry and of the matching sale."""
        return_line = self.env.ref("l10n_br_fiscal.fo_devolucao_venda_devolucao_venda")
        return_line.fiscal_operation_id.fiscal_type = "return_in"
        self.product.icms_origin = icms_origin
        return_tax = self.find_icms_tax(
            in_state_id=in_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
            operation_line=return_line,
        )
        sale_tax = self.find_icms_tax(
            in_state_id=in_state_id,
            out_state_id=self.sp_state_id,
            ncm_id=self.ncm_48191000_id,
            ind_final=FINAL_CUSTOMER_NO,
        )
        self.assertTrue(sale_tax)
        return return_tax, sale_tax

    def test_icms_return_in_national_product_interstate(self):
        return_tax, sale_tax = self._find_return_in_icms_tax("0", self.sc_state_id)
        self.assertNotEqual(return_tax, self.icms_regulation.icms_imported_tax_id)
        self.assertEqual(return_tax, sale_tax)

    def test_icms_return_in_imported_product_internal(self):
        return_tax, sale_tax = self._find_return_in_icms_tax("1", self.sp_state_id)
        self.assertNotEqual(return_tax, self.icms_regulation.icms_imported_tax_id)
        self.assertEqual(return_tax, sale_tax)

    def test_icms_return_in_imported_product_interstate(self):
        return_tax, sale_tax = self._find_return_in_icms_tax("1", self.sc_state_id)
        self.assertEqual(return_tax, self.icms_regulation.icms_imported_tax_id)
        self.assertEqual(return_tax, sale_tax)

    def find_icms_tax(
        self, in_state_id, out_state_id, ncm_id, ind_final, operation_line=None
    ):
        self.partner.state_id = in_state_id
        self.company.partner_id.l10n_br_ie_code = False
        self.company.l10n_br_ie_code = False
        self.company.state_id = out_state_id
        self.product.ncm_id = ncm_id

        tax_icms, _ = self.icms_regulation.map_tax(
            company=self.company,
            partner=self.partner,
            product=self.product,
            nbm=self.nbm,
            operation_line=operation_line or self.venda_operation_line_id,
            ind_final=ind_final,
        )
        return tax_icms.filtered(lambda t: t.tax_domain == TAX_DOMAIN_ICMS)
