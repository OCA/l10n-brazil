# Copyright 2024 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from ..constants.fiscal import FINAL_CUSTOMER_NO, FINAL_CUSTOMER_YES, TAX_DOMAIN_PIS


@tagged("post_install", "-at_install")
class TestOperation(TransactionCase):
    def test_copy(self):
        """Test Operation copy()"""
        operation_venda = self.env.ref("l10n_br_fiscal.fo_venda")
        operation_venda_copy = operation_venda.copy()
        self.assertEqual(operation_venda_copy.name, "Venda")
        self.assertEqual(operation_venda_copy.code, "VD (Copy)")

    def test_bonificacao_line_definition(self):
        """Bonificação resolve linha para destinatário e produto quaisquer.

        ind_ie_dest e product_type são critério de match em _line_domain, onde
        vazio funciona como curinga, e a operação tem uma única linha. Se algum
        deles for fixado, a bonificação para não contribuinte, ou para produto
        sem classificação fiscal, fica sem linha e portanto sem CFOP e sem
        impostos.
        """
        operation = self.env.ref("l10n_br_fiscal.fo_bonificacao")
        partner = self.env["res.partner"].create(
            {"name": "Destinatário não contribuinte", "ind_ie_dest": "9"}
        )
        product = self.env["product.product"].create(
            {"name": "Produto sem tipo fiscal"}
        )
        line = operation.line_definition(self.env.company, partner, product)
        self.assertTrue(line, "bonificação ficou sem linha de operação")
        self.assertEqual(line.cfop_internal_id.code, "5910")

    def test_operation_line_is_icmsst_computed_field(self):
        """Operation Line ``is_icmsst`` should follow its CFOPs."""
        line_revenda = self.env.ref("l10n_br_fiscal.fo_venda_revenda")
        self.assertFalse(line_revenda.is_icmsst)

        line_revenda.cfop_internal_id = self.env.ref("l10n_br_fiscal.cfop_5403")
        self.assertTrue(line_revenda.is_icmsst)

    def test_venda_dedicated_icmsst_lines_are_flagged(self):
        """Sanity check on the dedicated ICMS ST demo Operation Lines: the
        "...ST" lines must be flagged ``is_icmsst`` and their regular
        counterparts must not."""
        self.assertFalse(self.env.ref("l10n_br_fiscal.fo_venda_venda").is_icmsst)
        self.assertTrue(self.env.ref("l10n_br_fiscal.fo_venda_vendast").is_icmsst)
        self.assertFalse(self.env.ref("l10n_br_fiscal.fo_venda_revenda").is_icmsst)
        self.assertTrue(self.env.ref("l10n_br_fiscal.fo_venda_revendast").is_icmsst)

    def test_line_definition_selects_icmsst_line(self):
        """``line_definition`` must prefer the dedicated "Revenda ST"
        Operation Line when the product/partner/company combination is
        subject to ICMS ST, and keep the regular "Revenda" line otherwise.
        """
        operation_venda = self.env.ref("l10n_br_fiscal.fo_venda")
        line_revenda = self.env.ref("l10n_br_fiscal.fo_venda_revenda")
        line_revenda_st = self.env.ref("l10n_br_fiscal.fo_venda_revendast")

        company = self.env.ref("base.main_company")
        partner = self.env.ref("l10n_br_base.res_partner_akretion")
        product = self.env.ref("product.product_product_1")

        company.icms_regulation_id = self.env.ref("l10n_br_fiscal.tax_icms_regulation")
        company.state_id = self.env.ref("base.state_br_sp")
        partner.state_id = self.env.ref("base.state_br_sp")
        partner.ind_ie_dest = "1"
        product.fiscal_type = "00"
        product.ncm_id = self.env.ref("l10n_br_fiscal.ncm_48191000")
        product.cest_id = self.env.ref("l10n_br_fiscal.cest_2112300")

        # Product/partner/company combination subject to ICMS ST: the
        # dedicated "Revenda ST" line must be selected.
        line = operation_venda.line_definition(company, partner, product)
        self.assertEqual(line, line_revenda_st)

        # A product not subject to ICMS ST must still get the regular line.
        product.cest_id = False
        line = operation_venda.line_definition(company, partner, product)
        self.assertEqual(line, line_revenda)

    def test_line_definition_selects_icmsst_line_for_purchase(self):
        """Same behavior on the purchase side, where the regular and ICMS
        ST lines ("Compra para industrialização" / "... com ST") are
        otherwise equally specific (no ``product_type`` set on either),
        so ``is_icmsst`` is what breaks the tie. Uses ``fiscal_type="04"``
        because it isn't claimed by any of the other, more specific
        "Compras" lines (resale="00", fixed asset="08", consumption="07",
        service="09"), so it doesn't introduce an unrelated tie-breaker."""
        operation_compras = self.env.ref("l10n_br_fiscal.fo_compras")
        line_compras = self.env.ref("l10n_br_fiscal.fo_compras_compras")
        line_compras_st = self.env.ref("l10n_br_fiscal.fo_compras_compras_st")

        company = self.env.ref("base.main_company")
        partner = self.env.ref("l10n_br_base.res_partner_akretion")
        product = self.env.ref("product.product_product_1")

        company.icms_regulation_id = self.env.ref("l10n_br_fiscal.tax_icms_regulation")
        company.state_id = self.env.ref("base.state_br_sp")
        partner.state_id = self.env.ref("base.state_br_sp")
        product.tax_icms_or_issqn = "icms"
        product.fiscal_type = "04"
        product.ncm_id = self.env.ref("l10n_br_fiscal.ncm_48191000")
        product.cest_id = self.env.ref("l10n_br_fiscal.cest_2112300")

        line = operation_compras.line_definition(company, partner, product)
        self.assertEqual(line, line_compras_st)

        product.cest_id = False
        line = operation_compras.line_definition(company, partner, product)
        self.assertEqual(line, line_compras)

    def test_line_definition_without_dedicated_icmsst_line_is_unaffected(self):
        """When a Fiscal Operation has no dedicated ICMS ST line at all,
        ``line_definition`` must keep its historical behavior and not
        filter by ``is_icmsst``, so existing setups that don't use this
        feature are unaffected."""
        operation = self.env["l10n_br_fiscal.operation"].create(
            {
                "code": "TESTOP",
                "name": "Test Operation",
                "fiscal_operation_type": "out",
                "fiscal_type": "sale",
                "state": "approved",
            }
        )
        line = self.env["l10n_br_fiscal.operation.line"].create(
            {
                "fiscal_operation_id": operation.id,
                "name": "Test Line",
                "cfop_internal_id": self.env.ref("l10n_br_fiscal.cfop_5102").id,
                "state": "approved",
            }
        )
        self.assertFalse(line.is_icmsst)

        company = self.env.ref("base.main_company")
        partner = self.env.ref("l10n_br_base.res_partner_akretion")
        product = self.env.ref("product.product_product_1")

        company.icms_regulation_id = self.env.ref("l10n_br_fiscal.tax_icms_regulation")
        company.state_id = self.env.ref("base.state_br_sp")
        partner.state_id = self.env.ref("base.state_br_sp")
        product.ncm_id = self.env.ref("l10n_br_fiscal.ncm_48191000")
        product.cest_id = self.env.ref("l10n_br_fiscal.cest_2112300")

        self.assertEqual(operation.line_definition(company, partner, product), line)

    def test_most_specific_tax_definition_prevails(self):
        """A tax definition restricted to the NCM prevails over a generic one
        of the same tax group, even when the generic one is created later."""
        line = self.env["l10n_br_fiscal.operation.line"].create(
            {
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_venda").id,
                "name": "Test Tax Definition Specificity",
                "cfop_internal_id": self.env.ref("l10n_br_fiscal.cfop_5102").id,
            }
        )
        ncm = self.env.ref("l10n_br_fiscal.ncm_48191000")
        pis_065 = self.env.ref("l10n_br_fiscal.tax_pis_0_65")
        pis_165 = self.env.ref("l10n_br_fiscal.tax_pis_1_65")
        for tax, ncms in ((pis_065, ncm), (pis_165, ncm.browse())):
            self.env["l10n_br_fiscal.tax.definition"].create(
                {
                    "fiscal_operation_line_id": line.id,
                    "tax_group_id": self.env.ref("l10n_br_fiscal.tax_group_pis").id,
                    "tax_id": tax.id,
                    "ncm_ids": [(6, 0, ncms.ids)],
                }
            )

        company = self.env.ref("base.main_company")
        partner = self.env.ref("l10n_br_base.res_partner_akretion")
        product = self.env.ref("product.product_product_1")
        no_service = {
            "city_taxation_code": self.env["l10n_br_fiscal.city.taxation.code"],
            "national_taxation_code": self.env["l10n_br_fiscal.national.taxation.code"],
            "service_type": self.env["l10n_br_fiscal.service.type"],
        }
        product.ncm_id = ncm
        taxes = line.map_fiscal_taxes(company, partner, product, **no_service)
        self.assertEqual(taxes["taxes"][TAX_DOMAIN_PIS], pis_065)

        product.ncm_id = self.env.ref("l10n_br_fiscal.ncm_94013090")
        taxes = line.map_fiscal_taxes(company, partner, product, **no_service)
        self.assertEqual(taxes["taxes"][TAX_DOMAIN_PIS], pis_165)


class TestOperationLineIndFinal(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.partner = cls.env["res.partner"].create({"name": "Partner Ind Final"})
        cls.product = cls.env["product.product"].create({"name": "Product Ind Final"})

        cls.operation = cls._create_operation("IND FINAL", "Operation Ind Final")
        cls.line_any = cls._create_line(cls.operation, "Any", False)
        cls.line_final = cls._create_line(cls.operation, "Final", FINAL_CUSTOMER_YES)
        cls.line_resale = cls._create_line(cls.operation, "Resale", FINAL_CUSTOMER_NO)

    @classmethod
    def _create_operation(cls, code, name):
        return cls.env["l10n_br_fiscal.operation"].create(
            {
                "code": code,
                "name": name,
                "fiscal_operation_type": "out",
                "state": "approved",
            }
        )

    @classmethod
    def _create_line(cls, operation, name, ind_final):
        return cls.env["l10n_br_fiscal.operation.line"].create(
            {
                "fiscal_operation_id": operation.id,
                "name": name,
                "ind_final": ind_final,
                "state": "approved",
            }
        )

    def _line_definition(self, operation, ind_final=None):
        return operation.line_definition(
            company=self.env.company,
            partner=self.partner,
            product=self.product,
            ind_final=ind_final,
        )

    def test_line_ind_final_yes(self):
        """A final consumption operation picks the line set to Yes"""
        self.assertEqual(
            self._line_definition(self.operation, FINAL_CUSTOMER_YES),
            self.line_final,
        )

    def test_line_ind_final_no(self):
        """An operation that is not for final consumption picks the line set
        to No, instead of the generic line that comes first"""
        self.assertEqual(
            self._line_definition(self.operation, FINAL_CUSTOMER_NO),
            self.line_resale,
        )

    def test_line_without_ind_final(self):
        """Lines that leave the indicator empty keep matching any operation,
        as they did before the criterion existed"""
        operation = self._create_operation("IND FINAL 2", "Operation Any Ind Final")
        line_any = self._create_line(operation, "Any", False)

        for ind_final in (FINAL_CUSTOMER_YES, FINAL_CUSTOMER_NO, None):
            self.assertEqual(self._line_definition(operation, ind_final), line_any)
