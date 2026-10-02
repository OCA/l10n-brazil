# Copyright (C) 2023-Today - Akretion (<http://www.akretion.com>).
# @author Magno Costa <magno.costa@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).


from odoo import Command

from odoo.addons.stock_picking_invoicing.tests.common import (
    TestStockPickingInvoicingCommon,
)
from odoo.addons.stock_picking_invoicing.tests.tools import (
    create_with_form_inv_onshipping,
    create_with_form_return_picking,
)

from .tools import (
    create_and_configure_br_company,
    create_br_journal_and_set_fiscal_ops,
    create_with_form_br_stock_picking,
)


class TestBrPickingInvoicingCommon(TestStockPickingInvoicingCommon):
    chart_template = "generic_coa"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Give the test user access to the main company, needed by the data
        # shared between companies (base.main_company is a base data record,
        # it does not require demo data)
        cls.env.user.company_ids |= cls.env.ref("base.main_company")
        cls.get_default_groups()

        # Fiscal Operations common to all companies
        cls.op_simples_remessa = cls.env.ref("l10n_br_fiscal.fo_simples_remessa")
        cls.op_bonificacao = cls.env.ref("l10n_br_fiscal.fo_bonificacao")
        cls.op_entrada_remessa = cls.env.ref("l10n_br_fiscal.fo_entrada_remessa")

        cls.op_simples_remessa.deductible_taxes = True
        cls.op_bonificacao.deductible_taxes = True
        cls.op_entrada_remessa.deductible_taxes = True
        # The Deductible Taxes False case has a specific test.

        # company_1_data configuration: it is the default company that comes
        # with the test automatically, needed to validate fiscal_tax_ids.
        cls.company_test = cls.env.company
        cls.env.company.write(
            {
                "tax_framework": "1",
                "is_industry": "True",
                "ripi": "True",
                "piscofins_id": cls.env.ref(
                    "l10n_br_fiscal.tax_pis_cofins_simples_nacional"
                ).id,
                "tax_ipi_id": cls.env.ref("l10n_br_fiscal.tax_ipi_outros").id,
                "tax_icms_id": cls.env.ref("l10n_br_fiscal.tax_icms_sn_com_credito").id,
                "legal_nature_id": cls.env.ref("l10n_br_fiscal.legal_nature_2062").id,
                "cnae_main_id": cls.env.ref("l10n_br_fiscal.cnae_3101200").id,
                "document_type_id": cls.env.ref("l10n_br_fiscal.document_55").id,
                "tax_classification_id": cls.env.ref(
                    "l10n_br_fiscal.tax_classification_000001"
                ).id,
            }
        )
        cls.fiscal_ops = (
            cls.op_simples_remessa | cls.op_bonificacao | cls.op_entrada_remessa
        )
        create_br_journal_and_set_fiscal_ops(cls.env, cls.env.company, cls.fiscal_ops)

        cls.pay_term_30_60 = cls.env["account.payment.term"].create(
            {
                "name": "30% na vista + 70% em 30 dias (teste)",
                "line_ids": [
                    Command.create(
                        {"value": "percent", "value_amount": 30.0, "nb_days": 0}
                    ),
                    Command.create(
                        {"value": "percent", "value_amount": 70.0, "nb_days": 30}
                    ),
                ],
            }
        )

        # Partners used in the tests, one main and another Delivery Address.
        data_res_partner = {
            "name": "Cliente 2 -SP - Simples Nacional",
            "legal_name": "Cliente 2 SN - SP",
            "country_id": cls.env.ref("base.br").id,
            "state_id": cls.env.ref("base.state_br_sp").id,
            "city_id": cls.env.ref("l10n_br_base.city_3550308").id,
            "zip": "18125-000",
            "street_name": "Rua A",
            "street_number": "1",
            "district": "Bela Vista",
            "vat": "62.185.456/0001-20",
            "l10n_br_ie_code": "887.273.429.152",
            "fiscal_profile_id": cls.env.ref(
                "l10n_br_fiscal.partner_fiscal_profile_snc"
            ).id,
            "property_payment_term_id": cls.pay_term_30_60.id,
        }
        cls.partner_br_stock_1 = cls.env["res.partner"].create(data_res_partner)

        data_res_partner_delivery_address = {
            "name": "Cliente 2 - SP - Endereço Entrega",
            "legal_name": "Cliente 2 - SP - Endereço Entrega",
            "country_id": cls.env.ref("base.br").id,
            "state_id": cls.env.ref("base.state_br_sp").id,
            "city_id": cls.env.ref("l10n_br_base.city_3550308").id,
            "zip": "04583-120",
            "street_name": "Rua B",
            "street_number": "1",
            "district": "Bela Vista",
            "vat": "84.634.860/0001-77",
            "l10n_br_ie_code": "811.510.100.755",
            "fiscal_profile_id": cls.env.ref(
                "l10n_br_fiscal.partner_fiscal_profile_snc"
            ).id,
            "property_payment_term_id": cls.pay_term_30_60.id,
            # Contact Information
            "company_type": "person",
            "type": "delivery",
            "parent_id": cls.partner_br_stock_1.id,
        }
        cls.partner_br_stock_1_delivery_address = cls.env["res.partner"].create(
            data_res_partner_delivery_address
        )

        # The Pickings used by the module tests (picking_out_br_*) are created
        # in the setUpClass of each class that uses them (see
        # test_invoicing_picking.py): this way the classes that inherit this
        # common without using them (e.g. l10n_br_sale_stock) do not pay for
        # their creation. Here there is only what is common: companies,
        # partners and Fiscal Operations.

    # Classmethods: the module Pickings are created in the `setUpClass` of the
    # classes that use them (see the comment in the test_invoicing_picking.py
    # setUpClass) and depend only on the class data.
    @classmethod
    def create_picking_br_company(
        cls, company, code="outgoing", delivery_address=False
    ):
        """Create a company Picking through the Form.

        :param code: Picking Type `code`, which defines the Picking:
            "outgoing" (Outgoing, default, Outgoing Fiscal Operations and
            three lines) or "incoming" (Incoming, Incoming Fiscal Operation
            -- `op_entrada_remessa` -- and one line, used by the Vendor Bill
            tests).
        :param delivery_address: uses the Delivery Address as Partner (only
            makes sense in the Outgoing Picking).
        """
        is_out = code == "outgoing"
        picking_vals = {
            "partner_id": cls.partner_br_stock_1,
            "picking_type_id": cls.env["stock.picking.type"].search(
                [("company_id", "=", company.id), ("code", "=", code)], limit=1
            ),
            "fiscal_operation_id": (
                cls.op_simples_remessa if is_out else cls.op_entrada_remessa
            ),
            "company_id": company,
        }
        if delivery_address:
            picking_vals |= {"partner_id": cls.partner_br_stock_1_delivery_address}

        # The first line is the same in both Pickings. The line Fiscal
        # Operations are written AFTER the save: the Form of
        # `create_with_form_br_stock_picking` only applies `product_id` and
        # `product_uom_qty` on each line.
        move_vals = [{"product_id": cls.product_storable_1, "product_uom_qty": 2}]
        if is_out:
            move_vals += [
                {"product_id": cls.product_storable_2, "product_uom_qty": 2},
                {"product_id": cls.product_storable_1, "product_uom_qty": 2},
            ]

        picking_br = create_with_form_br_stock_picking(cls.env, picking_vals, move_vals)
        if is_out:
            picking_br.move_ids[2].fiscal_operation_id = cls.op_bonificacao
        return picking_br

    def create_empresa_lucro_presumido(self):
        """Create and configure the Lucro Presumido Company used by the tests.

        Called only by the tests that need the Company (not in the
        `setUpClass`): this way the classes that inherit this common without
        using it do not pay for the creation of the Company, the Chart of
        Accounts and the Journals.
        """

        # Lucro Presumido Company
        legal_nature_2062 = self.env["l10n_br_fiscal.legal.nature"].search(
            [("code", "=", "206-2")]
        )
        fiscal_cnae_3101200 = self.env["l10n_br_fiscal.cnae"].search(
            [("code", "=", "3101-2/00")]
        )
        data_company_lp = {
            "name": "Empresa Lucro Presumido 1",
            "legal_name": "Empresa Lucro Presumido 1",
            "country_id": self.env.ref("base.br").id,
            "state_id": self.env.ref("base.state_br_sp").id,
            "city_id": self.env.ref("l10n_br_base.city_3550308").id,
            "zip": "01311-000",
            "street_name": "Avenida Paulista",
            "street_number": "1",
            "district": "Bela Vista",
            "vat": "37.402.925/0001-79",
            "l10n_br_ie_code": "078.016.350.838",
            "tax_framework": "3",
            "profit_calculation": "presumed",
            "is_industry": True,
            "ripi": True,
            "icms_regulation_id": self.env.ref("l10n_br_fiscal.tax_icms_regulation").id,
            "legal_nature_id": legal_nature_2062.id,
            "cnae_main_id": fiscal_cnae_3101200.id,
            "piscofins_id": self.env.ref("l10n_br_fiscal.tax_pis_cofins_columativo").id,
            "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
            "tax_classification_id": self.env.ref(
                "l10n_br_fiscal.tax_classification_000001"
            ).id,
        }
        company_lp = create_and_configure_br_company(
            self.env,
            data_company_lp,
            self.op_simples_remessa | self.op_bonificacao | self.op_entrada_remessa,
        )
        # The Company Regime Taxes reach the lines through Source 1 of
        # `operation_line.map_fiscal_taxes`, which reads the COMPANY tax
        # definitions. In the UI they are created by the `tax_icms_id` and
        # `piscofins_id` onchanges (`res_company._set_tax_definition`), which
        # do not run in a `create` -- that is why the fixture calls the same
        # methods, without repeating the definition values here.
        company_lp._onchange_tax_icms_id()
        company_lp._onchange_piscofins_id()

        return company_lp

    def create_empresa_simples_nacional(self):
        # Simples Nacional Company
        legal_nature_2062 = self.env["l10n_br_fiscal.legal.nature"].search(
            [("code", "=", "206-2")]
        )
        fiscal_cnae_3101200 = self.env["l10n_br_fiscal.cnae"].search(
            [("code", "=", "3101-2/00")]
        )
        tax_classification_000001 = self.env[
            "l10n_br_fiscal.tax.classification"
        ].search([("code", "=", "000001")])
        data_company_sn = {
            "name": "Empresa Simples Nacional 1",
            "legal_name": "Empresa Simples Nacional 1",
            "country_id": self.env.ref("base.br").id,
            "state_id": self.env.ref("base.state_br_sp").id,
            "city_id": self.env.ref("l10n_br_base.city_3550308").id,
            "zip": "18125-000",
            "street_name": "Rua A",
            "street_number": "1",
            "district": "Bela Vista",
            "vat": "69.330.888/0001-27",
            "l10n_br_ie_code": "755.338.250.133",
            "tax_framework": "1",
            "legal_nature_id": legal_nature_2062.id,
            "cnae_main_id": fiscal_cnae_3101200.id,
            "piscofins_id": self.env.ref(
                "l10n_br_fiscal.tax_pis_cofins_simples_nacional"
            ).id,
            "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
            # Simples Nacional
            "tax_ipi_id": self.env.ref("l10n_br_fiscal.tax_ipi_outros").id,
            "tax_icms_id": self.env.ref("l10n_br_fiscal.tax_icms_sn_com_credito").id,
            "annual_revenue": "815000.00",
            "tax_classification_id": tax_classification_000001.id,
        }
        company_sn = create_and_configure_br_company(
            self.env,
            data_company_sn,
            self.op_simples_remessa | self.op_bonificacao | self.op_entrada_remessa,
        )
        # The Simples Taxes reach the lines through Source 1 of
        # `operation_line.map_fiscal_taxes` (COMPANY tax definitions): this is
        # how the ICMS CSOSN 101 enters, since the ICMS Regulation is not
        # consulted outside the Normal Regime, and so do the Simples
        # PIS/COFINS. In the UI the definitions are created by the
        # `tax_icms_id` and `piscofins_id` onchanges
        # (`res_company._set_tax_definition`), which do not run in a
        # `create` -- that is why the fixture calls the same methods.
        company_sn._onchange_tax_icms_id()
        company_sn._onchange_piscofins_id()

        return company_sn

    @classmethod
    def get_default_groups(cls):
        groups = super().get_default_groups()
        groups |= (
            cls.env.ref("l10n_br_fiscal.group_user")
            | cls.env.ref("l10n_br_fiscal.group_manager")
            | cls.env.ref("stock.group_stock_manager")
        )

        module_l10n_br_nfe = cls.env["ir.module.module"].search(
            [("name", "=", "l10n_br_nfe")]
        )
        if module_l10n_br_nfe and module_l10n_br_nfe.state == "installed":
            groups |= cls.env.ref("l10n_br_nfe.group_manager")

        return groups

    def _change_user_company(self, company):
        self.env.user.company_ids += company
        self.env.user.company_id = company

    def invoice_pickings(self, pickings):
        """Send the Picking(s) to the invoicing wizard.
        Check the Invoice(s) created and that no other account.move was
        created in the meantime.
        """
        nb_invoice_before = self.env["account.move"].search_count([])
        invoices = create_with_form_inv_onshipping(self.env, pickings)
        self.check_br_invoice_created(pickings, invoices)
        self.assertEqual(
            nb_invoice_before,
            self.env["account.move"].search_count([]) - len(invoices),
            "No other Invoice should have been created.",
        )
        return invoices

    def check_br_invoice_created(self, pickings, invoices):
        """Check the Invoice(s) created from the given Picking(s).
        The parent module generic assertions are NOT reused through
        `super().check_invoice_created`:
        two of them do not hold in Brazil -- `inv_line.tax_ids` can be empty
        (the localization taxes are in `fiscal_tax_ids`) with the test data.
        `tax_ids` is only checked in test_05 (Lucro Presumido company, which
        has the accounting taxes) -- see the comment in the loop below.
        """
        for picking in pickings:
            self.assertEqual(picking.invoice_state, "invoiced")
            # Check the Price Values because this is used in the Stock
            # Valuation, the core method is called by the Validate button
            for pck_line in picking.move_ids:
                # In Brazil the case of Delivery Orders without a link to a
                # Sale Order must bring the Cost Price by default and not the
                # Sale one, e.g.: Simples Remessa, Remessa for
                # Industrialization and so on, but the value informed by the
                # user must have priority.
                # The stock/core methods change the value to negative, that is
                # why the abs
                if pck_line.fiscal_operation_id != self.op_entrada_remessa:
                    self.assertEqual(
                        abs(pck_line.price_unit),
                        pck_line.product_id.with_company(
                            pck_line.company_id
                        ).standard_price,
                    )

            for invoice in invoices:
                self.assertTrue(invoice, "Invoice is not created.")
                self.assertIn(invoice, picking.invoice_ids)
                self.assertIn(picking, invoice.picking_ids)
                # The Invoice is created with the Picking Invoicing Partner
                # (`picking._get_partner_to_invoice()`: the partner Invoicing
                # Address in stock_picking_invoicing, or the Sale Order
                # `partner_invoice_id` when the Picking comes from an SO -- see
                # l10n_br_sale_stock, test_05). The assertion below holds for
                # the partners of this common fixtures, which have no
                # Invoicing Address different from the main one; with a
                # distinct Invoicing Address the Invoice is created with it
                # and the Picking partner goes to the `partner_shipping_id`
                # (`_get_fiscal_partner`).
                self.assertEqual(invoice.partner_id, picking.partner_id)
                self.assertTrue(
                    invoice.fiscal_operation_id,
                    "Mapping fiscal operation on wizard to create invoice fail.",
                )
                self.assertTrue(
                    invoice.fiscal_document_id,
                    "Mapping Fiscal Documentation_id on wizard to create invoice fail.",
                )
                self.assertTrue(
                    invoice.invoice_line_ids, "Error to create invoice line."
                )
                for line in invoice.invoice_line_ids:
                    # Validate the main fields for the Fiscal mapping
                    self.assertTrue(
                        line.fiscal_operation_id, "Missing Fiscal Operation."
                    )
                    self.assertTrue(
                        line.fiscal_operation_line_id, "Missing Fiscal Operation Line."
                    )

                    # Price Unit e Fiscal Price devem ser positivos
                    mv_line_price_unit = picking.move_ids.filtered(
                        lambda mv, line=line: mv.product_id == line.product_id
                    )
                    self.assertTrue(
                        mv_line_price_unit,
                        "Stock Move of the Invoice Line product was not found.",
                    )
                    price_unit_mv_line = mv_line_price_unit.mapped("price_unit")[0]
                    if line.fiscal_operation_id != self.op_entrada_remessa:
                        self.assertEqual(
                            line.price_unit,
                            price_unit_mv_line,
                        )
                        self.assertEqual(
                            line.fiscal_price,
                            price_unit_mv_line,
                        )
                    # `tax_ids` (ACCOUNTING tax) is only filled if the document
                    # company has the fiscal group -> account.tax.group ->
                    # account.tax map, created by
                    # `account.chart.template.load_fiscal_taxes([company])`. The
                    # fixture company (`company_1_data`) uses `generic_coa` and
                    # has no group with `fiscal_tax_group_id`, so here the
                    # field is ALWAYS empty and the assertion would have
                    # nothing to validate -- it is what already appeared in CI
                    # as a browse failure at
                    # models/stock_invoice_onshipping.py:105, which does not
                    # happen in the Lucro Presumido company nor when installing
                    # the l10n_br_account/l10n_br_stock_account modules in
                    # sequence. To be worth it, the plan taxes would have to be
                    # loaded (64 Taxes / 25 groups) in ALL classes that inherit
                    # this common, in the setUpClass:
                    #   env["account.chart.template"].load_fiscal_taxes(
                    #       companies=[company]
                    #   )
                    #   company._onchange_tax_icms_id()
                    #   company._onchange_piscofins_id()
                    # Measured on 02/12/2026: +2,302 queries / +1.7 s per test
                    # class and +14% queries in the module suite, to validate a
                    # field that test_05 already covers.
                    # The `tax_ids` verification is in test_05 (Lucro
                    # Presumido), whose company loads the taxes:
                    # test_invoicing_picking.py::test_05 (LP)
                    # self.assertTrue(
                    #     line.tax_ids, "Error to map Sale Tax in invoice.line."
                    # )
                    self.assertTrue(
                        line.fiscal_tax_ids,
                        "Error to map fiscal_tax_ids in invoice line.",
                    )
                    self.assertTrue(
                        line.ind_final,
                        "Error field ind_final in Invoice Line not None",
                    )
                    # Check that the Invoice tax_ids field equals the Picking one
                    mv_line = picking.move_ids.filtered(
                        lambda ln, line=line: (
                            ln.product_id == line.product_id
                            and ln.fiscal_operation_id == line.fiscal_operation_id
                        )
                    )
                    self.assertEqual(
                        line.tax_ids,
                        mv_line.tax_ids,
                        "Taxes in invoice lines are different from move lines.",
                    )

    def run_picking_devolution(self, picking):
        picking_devolution = create_with_form_return_picking(self.env, picking)
        return_fiscal_op = picking.fiscal_operation_id.return_fiscal_operation_id
        self.assertEqual(picking_devolution.invoice_state, "2binvoiced")
        self.assertTrue(
            picking_devolution.fiscal_operation_id, "Missing Fiscal Operation."
        )
        self.assertEqual(
            picking_devolution.fiscal_operation_id,
            return_fiscal_op,
            "Wrong Return Fiscal Operation in the Devolution Picking.",
        )
        for line in picking_devolution.move_ids:
            self.assertEqual(line.invoice_state, "2binvoiced")
            # Validate the main fields for the Fiscal mapping
            self.assertTrue(line.fiscal_operation_id, "Missing Fiscal Operation.")
            self.assertEqual(
                line.fiscal_operation_id,
                return_fiscal_op,
                "Wrong Return Fiscal Operation the Devolution Picking.",
            )
            self.assertTrue(
                line.fiscal_operation_line_id, "Missing Fiscal Operation Line."
            )
            self.assertIn(
                line.fiscal_operation_line_id,
                return_fiscal_op.line_ids,
                "Return move line does not belong to the Return Fiscal Operation.",
            )
        self.picking_move_state(picking_devolution)
        self.assertEqual(picking_devolution.state, "done", "Change state fail.")
        return picking_devolution
