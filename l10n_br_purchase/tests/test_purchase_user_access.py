# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import Form, TransactionCase, new_test_user, tagged

from odoo.addons.l10n_br_fiscal.tests.tools import load_fiscal_fixture_files

PURCHASE_USER_FISCAL_MODELS = (
    "l10n_br_fiscal.cfop",
    "l10n_br_fiscal.document.type",
    "l10n_br_fiscal.document.serie",
    "l10n_br_fiscal.operation",
    "l10n_br_fiscal.operation.line",
    "l10n_br_fiscal.tax",
    "l10n_br_fiscal.tax.classification",
    "l10n_br_fiscal.product.genre",
    "l10n_br_fiscal.tax.group",
    "l10n_br_fiscal.cst",
    "l10n_br_fiscal.cest",
    "l10n_br_fiscal.nbs",
    "l10n_br_fiscal.service.type",
    "l10n_br_fiscal.city.taxation.code",
    "l10n_br_fiscal.national.taxation.code",
    "l10n_br_fiscal.comment",
    "l10n_br_fiscal.icms.relief",
    "l10n_br_fiscal.operation.indicator",
    "l10n_br_fiscal.simplified.tax",
    "l10n_br_fiscal.simplified.tax.range",
    "l10n_br_fiscal.tax.ipi.guideline",
    "l10n_br_fiscal.tax.pis.cofins",
    "l10n_br_fiscal.tax.pis.cofins.base",
    "l10n_br_fiscal.tax.pis.cofins.credit",
)


@tagged("post_install", "-at_install")
class TestPurchaseUserAccess(TransactionCase):
    """A purchase user must operate a fiscal PO without the Fiscal User group."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_fiscal_fixture_files(cls.env)
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.partner = cls.env.ref("l10n_br_base.res_partner_amd")
        cls.product = cls.env.ref("product.product_product_7")
        cls.product.standard_price = 100.0
        cls.service = cls.env.ref("product.product_product_1")
        cls.purchase_user = new_test_user(
            cls.env,
            login="l10n_br_purchase_user",
            groups="purchase.group_purchase_user",
            company_id=cls.company.id,
        )

    def _purchase_env(self):
        return self.env(
            user=self.purchase_user,
            context=dict(
                self.env.context,
                allowed_company_ids=self.company.ids,
                tracking_disable=True,
            ),
        )

    def test_purchase_user_has_no_fiscal_group(self):
        self.assertFalse(
            self.purchase_user.has_group("l10n_br_fiscal.group_user"),
            "The purchase user must not receive Fiscal User rights.",
        )

    def test_purchase_user_can_search_fiscal_catalogs(self):
        env = self._purchase_env()
        for model_name in PURCHASE_USER_FISCAL_MODELS:
            with self.subTest(model=model_name):
                env[model_name].name_search("", limit=1)

    def test_purchase_user_can_create_product_purchase_order(self):
        env = self._purchase_env()
        order_form = Form(
            env["purchase.order"].with_context(default_company_id=self.company.id)
        )
        order_form.partner_id = self.partner
        with order_form.order_line.new() as line_form:
            line_form.product_id = self.product
            line_form.product_qty = 1.0
        purchase_order = order_form.save()
        line = purchase_order.order_line.filtered(lambda ln: not ln.display_type)
        self.assertTrue(line.fiscal_operation_id)
        self.assertTrue(line.cfop_id)
        self.assertTrue(line.fiscal_tax_ids)

    def test_purchase_user_can_map_piscofins_taxes(self):
        env = self._purchase_env()
        company = env["res.company"].browse(self.company.id)
        piscofins = company.piscofins_id
        self.assertTrue(piscofins)
        self.assertTrue(piscofins.tax_pis_id)
        self.assertTrue(piscofins.tax_cofins_id)
        order_form = Form(
            env["purchase.order"].with_context(default_company_id=self.company.id)
        )
        order_form.partner_id = self.partner
        with order_form.order_line.new() as line_form:
            line_form.product_id = self.product
            line_form.product_qty = 1.0
        purchase_order = order_form.save()
        line = purchase_order.order_line.filtered(lambda ln: not ln.display_type)
        mapping = line.fiscal_operation_line_id.map_fiscal_taxes(
            company=line.company_id,
            partner=line.partner_id,
            product=line.product_id,
            ncm=line.ncm_id,
            nbm=line.nbm_id,
            nbs=line.nbs_id,
            cest=line.cest_id,
            city_taxation_code=line.city_taxation_code_id,
            national_taxation_code=line.national_taxation_code_id,
            service_type=line.service_type_id,
            ind_final=line.ind_final,
            tax_classification=line.tax_classification_id,
        )
        mapped_taxes = env["l10n_br_fiscal.tax"]
        for tax in mapping["taxes"].values():
            mapped_taxes |= tax
        self.assertTrue(mapped_taxes)

    def test_purchase_user_can_select_service_type_and_nbs(self):
        env = self._purchase_env()
        service_type = env.ref("l10n_br_fiscal.service_type_105")
        nbs = env.ref("l10n_br_fiscal.nbs_114021100")
        order_form = Form(
            env["purchase.order"].with_context(default_company_id=self.company.id)
        )
        order_form.partner_id = self.partner
        with order_form.order_line.new() as line_form:
            line_form.product_id = self.service
            line_form.product_qty = 1.0
        purchase_order = order_form.save()
        line = purchase_order.order_line.filtered(lambda ln: not ln.display_type)
        self.assertTrue(
            env["l10n_br_fiscal.service.type"].name_search(service_type.code, limit=1)
        )
        self.assertTrue(env["l10n_br_fiscal.nbs"].name_search(nbs.code, limit=1))
        line.write({"service_type_id": service_type.id, "nbs_id": nbs.id})
        self.assertEqual(line.service_type_id, service_type)
        self.assertEqual(line.nbs_id, nbs)
