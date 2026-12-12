# Copyright 2024 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from datetime import timedelta

from odoo import fields
from odoo.exceptions import ValidationError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase

from ..constants.fiscal import FINAL_CUSTOMER_NO, FINAL_CUSTOMER_YES


@tagged("post_install", "-at_install")
class TestOperation(TransactionCase):
    def test_copy(self):
        """Test Operation copy()"""
        operation_venda = self.env.ref("l10n_br_fiscal.fo_venda")
        operation_venda_copy = operation_venda.copy()
        self.assertEqual(operation_venda_copy.name, "Venda")
        self.assertEqual(operation_venda_copy.code, "VD (Copy)")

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
        otherwise equally specific (no ``product_types`` set on either),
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

    def test_bonificacao_line_definition(self):
        """Bonificação resolve linha para destinatário e produto quaisquer.

        ind_ie_dest e product_types são critério de match em _line_domain, onde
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

    def test_line_definition_tie_follows_sequence(self):
        operation = self.env["l10n_br_fiscal.operation"].create(
            {
                "code": "TESTSEQ",
                "name": "Test Operation Sequence",
                "fiscal_operation_type": "out",
                "fiscal_type": "sale",
                "state": "approved",
            }
        )
        first, second = self.env["l10n_br_fiscal.operation.line"].create(
            [
                {"fiscal_operation_id": operation.id, "name": name, "state": "approved"}
                for name in ("First", "Second")
            ]
        )
        partner = self.env.ref("l10n_br_base.res_partner_akretion")
        product = self.env.ref("product.product_product_1")
        definition = operation.line_definition(self.env.company, partner, product)
        self.assertEqual(definition, first)
        second.sequence = 1
        definition = operation.line_definition(self.env.company, partner, product)
        self.assertEqual(definition, second)

    def test_line_definition_with_several_origins(self):
        operation = self.env["l10n_br_fiscal.operation"].create(
            {
                "code": "TESTORIG",
                "name": "Test Operation Origins",
                "fiscal_operation_type": "out",
                "fiscal_type": "sale",
                "state": "approved",
            }
        )
        generic, imported = self.env["l10n_br_fiscal.operation.line"].create(
            [
                {"fiscal_operation_id": operation.id, "name": name, "state": "approved"}
                for name in ("Generic", "Imported")
            ]
        )
        imported.icms_origins = "1, 2, 3, 8"
        partner = self.env.ref("l10n_br_base.res_partner_akretion")
        product = self.env.ref("product.product_product_1")
        for origin, line in (("0", generic), ("2", imported), ("8", imported)):
            product.icms_origin = origin
            definition = operation.line_definition(self.env.company, partner, product)
            self.assertEqual(definition, line)
        with self.assertRaises(ValidationError):
            imported.icms_origins = "1,9"

    def _create_line_with_tax_definition(
        self, operation, require, with_product=False, ncm_ids=None
    ):
        line = self.env["l10n_br_fiscal.operation.line"].create(
            {
                "fiscal_operation_id": operation.id,
                "name": (
                    f"Line require={require} product={with_product} "
                    f"ncm={bool(ncm_ids)}"
                ),
                "cfop_internal_id": self.env.ref("l10n_br_fiscal.cfop_5102").id,
                "require_product_on_tax_definition": require,
            }
        )
        tax_def_vals = {
            "fiscal_operation_line_id": line.id,
            "type_in_out": "out",
            "tax_group_id": self.env.ref("l10n_br_fiscal.tax_group_icms").id,
        }
        if with_product:
            tax_def_vals["product_ids"] = [
                (6, 0, self.env.ref("product.product_product_1").ids)
            ]
        if ncm_ids:
            tax_def_vals["ncm_ids"] = ncm_ids
        self.env["l10n_br_fiscal.tax.definition"].create(tax_def_vals)
        return line

    def test_require_product_on_tax_definition(self):
        operation = self.env["l10n_br_fiscal.operation"].create(
            {
                "code": "TESTOP2",
                "name": "Test Operation Require Product",
                "fiscal_operation_type": "out",
                "fiscal_type": "sale",
                "state": "approved",
            }
        )

        line_wildcard_blocked = self._create_line_with_tax_definition(
            operation, require=True, with_product=False
        )
        with self.assertRaises(ValidationError) as ctx:
            line_wildcard_blocked.state = "approved"
        self.assertIn("Wildcard Tax Definitions", str(ctx.exception))

        line_wildcard_allowed = self._create_line_with_tax_definition(
            operation, require=True, with_product=True
        )
        line_wildcard_allowed.state = "approved"
        self.assertEqual(line_wildcard_allowed.state, "approved")

        ncm = self.env["l10n_br_fiscal.ncm"].search([], limit=1)
        line_restricted_allowed = self._create_line_with_tax_definition(
            operation, require=True, with_product=False, ncm_ids=[(6, 0, ncm.ids)]
        )
        line_restricted_allowed.state = "approved"
        self.assertEqual(line_restricted_allowed.state, "approved")

        line_unrestricted = self._create_line_with_tax_definition(
            operation, require=False, with_product=False
        )
        line_unrestricted.state = "approved"
        self.assertEqual(line_unrestricted.state, "approved")

    def _map_kwargs(self, company, partner, product):
        return {
            "company": company,
            "partner": partner,
            "product": product,
            "ncm": product.ncm_id,
            "nbm": self.env["l10n_br_fiscal.nbm"],
            "nbs": self.env["l10n_br_fiscal.nbs"],
            "cest": self.env["l10n_br_fiscal.cest"],
            "city_taxation_code": self.env["l10n_br_fiscal.city.taxation.code"],
            "national_taxation_code": self.env["l10n_br_fiscal.national.taxation.code"],
            "service_type": self.env["l10n_br_fiscal.service.type"],
        }

    def _tax_definition_for_cfop(self, operation_line, cfop, tax):
        return self.env["l10n_br_fiscal.tax.definition"].create(
            {
                "fiscal_operation_line_id": operation_line.id,
                "tax_group_id": tax.tax_group_id.id,
                "custom_tax": True,
                "tax_id": tax.id,
                "cst_id": tax.cst_out_id.id,
                "cfop_id": cfop.id,
                "state": "approved",
            }
        )

    def test_tax_definition_pinned_to_a_cfop_applies_only_there(self):
        """A tax definition with a CFOP must not reach the other CFOPs.

        The same Operation Line resolves the internal, the interstate and the
        export CFOP, so pinning the definition to the CFOP is the only way to
        tax an export apart from a domestic sale.
        """
        operation = self.env.ref("l10n_br_fiscal.fo_venda")
        operation_line = self.env.ref("l10n_br_fiscal.fo_venda_venda")
        company = self.env.company
        company.country_id = self.env.ref("base.br")
        company.state_id = self.env.ref("base.state_br_sp")
        company.icms_regulation_id = self.env.ref("l10n_br_fiscal.tax_icms_regulation")
        product = self.env.ref("product.product_product_1")
        product.fiscal_type = "04"
        product.ncm_id = self.env.ref("l10n_br_fiscal.ncm_48191000")

        icms_nt = self.env.ref("l10n_br_fiscal.tax_icms_nt")
        self._tax_definition_for_cfop(
            operation_line, self.env.ref("l10n_br_fiscal.cfop_7101"), icms_nt
        )

        abroad = self.env.ref("l10n_br_base.res_partner_exterior")
        abroad.ind_ie_dest = "1"
        mapping = operation_line.map_fiscal_taxes(
            **self._map_kwargs(company, abroad, product)
        )
        self.assertEqual(mapping["cfop"].code, "7101")
        self.assertEqual(mapping["taxes"].get("icms"), icms_nt)

        inland = self.env.ref("l10n_br_base.res_partner_akretion")
        inland.state_id = self.env.ref("base.state_br_sp")
        inland.ind_ie_dest = "1"
        mapping = operation_line.map_fiscal_taxes(
            **self._map_kwargs(company, inland, product)
        )
        self.assertEqual(mapping["cfop"].code, "5101")
        self.assertNotEqual(
            mapping["taxes"].get("icms"),
            icms_nt,
            "the definition of the export CFOP leaked into the domestic sale",
        )
        self.assertEqual(
            operation.line_definition(company, abroad, product), operation_line
        )

    def test_dashboard(self):
        """Pending documents count whatever their date, volumes only in the
        period, and each link of the card opens its own documents."""
        operation = self.env.ref("l10n_br_fiscal.fo_venda").copy()
        operation.state = "approved"
        buckets = operation._dashboard_buckets()
        old, to_send, authorized, cancelled = self.env[
            "l10n_br_fiscal.document"
        ].search([], limit=4)
        now = fields.Datetime.now()
        before = now - timedelta(days=40)
        old.write({"state_edoc": buckets["authorized"][0], "document_date": before})
        to_send.write({"state_edoc": buckets["2confirm"][0], "document_date": before})
        authorized.write({"state_edoc": buckets["authorized"][0], "document_date": now})
        cancelled.write({"state_edoc": buckets["cancelled"][0], "document_date": now})
        (old | to_send | authorized | cancelled).fiscal_operation_id = operation

        data = operation.get_operation_dashboard_data()
        self.assertEqual(data["number_2confirm"], 1)
        self.assertEqual(data["number_authorized"], 1)
        self.assertEqual(data["number_cancelled"], 1)
        self.assertIn(operation, operation.search([("dashboard_active", "=", True)]))
        action = operation.with_context(dashboard_bucket="cancelled").open_action()
        self.assertEqual(
            self.env["l10n_br_fiscal.document"].search(action["domain"]), cancelled
        )


@tagged("post_install", "-at_install")
class TestOperationLinePisCofins(TransactionCase):
    """PIS/COFINS mapping from the NCM, with the company regime as fallback."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente1_sp")
        cls.product = cls.env.ref("product.product_product_1")
        cls.line = cls.env.ref("l10n_br_fiscal.fo_venda_revenda")
        cls.ncm = cls.env.ref("l10n_br_fiscal.ncm_48191000")
        cls.product.fiscal_type = "00"
        cls.product.ncm_id = cls.ncm
        # Cold drinks: the rate depends on the buyer and the package volume
        cls.piscofins_varejo = cls.env.ref("l10n_br_fiscal.tax_piscofins_4310_415")
        cls.piscofins_demais = cls.env.ref("l10n_br_fiscal.tax_piscofins_4310_417")
        # Leave only the company regime (piscofins_id) as PIS/COFINS source
        cls.company.tax_definition_ids.filtered(
            lambda d: d.tax_domain in ("pis", "cofins")
        ).unlink()

    def _map_piscofins(self):
        taxes = self.line.map_fiscal_taxes(
            company=self.company,
            partner=self.partner,
            product=self.product,
            nbm=self.env["l10n_br_fiscal.nbm"],
            nbs=self.env["l10n_br_fiscal.nbs"],
            city_taxation_code=self.env["l10n_br_fiscal.city.taxation.code"],
            national_taxation_code=self.env["l10n_br_fiscal.national.taxation.code"],
            service_type=self.env["l10n_br_fiscal.service.type"],
        )["taxes"]
        return taxes.get("pis"), taxes.get("cofins")

    def test_ncm_without_rate_falls_back_to_company_regime(self):
        self.ncm.piscofins_ids = False
        self.assertEqual(
            self._map_piscofins(),
            (
                self.company.piscofins_id.tax_pis_id,
                self.company.piscofins_id.tax_cofins_id,
            ),
        )

    def test_ncm_with_single_rate(self):
        self.ncm.piscofins_ids = self.piscofins_varejo
        self.assertEqual(
            self._map_piscofins(),
            (self.piscofins_varejo.tax_pis_id, self.piscofins_varejo.tax_cofins_id),
        )

    def test_ncm_with_several_rates_does_not_fall_back(self):
        """An NCM with more than one rate needs configuration, the company
        regime must not be applied silently."""
        self.ncm.piscofins_ids = self.piscofins_varejo | self.piscofins_demais
        self.assertEqual(self._map_piscofins(), (None, None))

    def test_company_tax_definition_wins_over_fallback(self):
        """A company tax definition (e.g. one filtered by NCM) must not be
        overridden by the company regime fallback."""
        self.ncm.piscofins_ids = False
        pis = self.piscofins_demais.tax_pis_id
        self.env["l10n_br_fiscal.tax.definition"].create(
            {
                "company_id": self.company.id,
                "tax_group_id": pis.tax_group_id.id,
                "tax_id": pis.id,
                "cst_id": self.env.ref("l10n_br_fiscal.cst_pis_02").id,
                "is_taxed": True,
                "is_debit_credit": True,
                "custom_tax": True,
            }
        )
        self.assertEqual(self._map_piscofins()[0], pis)


@tagged("post_install", "-at_install")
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
