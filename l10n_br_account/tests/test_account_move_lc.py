# Copyright 2023 - TODAY Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# Copyright 2024 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import logging

from odoo import Command, fields
from odoo.tests import Form, tagged

from .common import AccountMoveBRCommon

_logger = logging.getLogger(__name__)


# flake8: noqa: F841
@tagged("post_install", "-at_install")
class AccountMoveLucroPresumido(AccountMoveBRCommon):
    chart_template = "generic_coa"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        _logger.info(
            "Using generic_coa chart template. "
            "Loading fiscal taxes for the test company."
        )
        cls.env["account.chart.template"].load_fiscal_taxes(
            companies=[cls.company_data["company"]]
        )

        cls.configure_normal_company_taxes()

        # Ensure the NFe user group is enabled so fiscal fields are available
        # on invoices when the l10n_br_nfe module is installed.
        nfe_user_group = cls.env.ref("l10n_br_nfe.group_user", raise_if_not_found=False)
        if nfe_user_group:
            cls.env.user.write({"group_ids": [Command.link(nfe_user_group.id)]})

        cls.move_out_venda = cls.init_invoice(
            "out_invoice",
            products=[cls.product_a],
            document_type=cls.env.ref("l10n_br_fiscal.document_55"),
            document_serie_id=cls.empresa_lc_document_55_serie_1,
            fiscal_operation=cls.env.ref("l10n_br_fiscal.fo_venda"),
            fiscal_operation_lines=[cls.env.ref("l10n_br_fiscal.fo_venda_venda")],
        )

        cls.move_out_venda_with_icms_reduction = cls.init_invoice(
            "out_invoice",
            products=[cls.product_a],
            document_type=cls.env.ref("l10n_br_fiscal.document_55"),
            document_serie_id=cls.empresa_lc_document_55_serie_1,
            fiscal_operation=cls.env.ref("l10n_br_fiscal.fo_venda"),
            fiscal_operation_lines=[cls.fo_sale_with_icms_reduction],
        )

        cls.move_out_simples_remessa = cls.init_invoice(
            "out_invoice",
            products=[cls.product_a],
            document_type=cls.env.ref("l10n_br_fiscal.document_55"),
            document_serie_id=cls.empresa_lc_document_55_serie_1,
            fiscal_operation=cls.env.ref("l10n_br_fiscal.fo_simples_remessa"),
            fiscal_operation_lines=[
                cls.env.ref("l10n_br_fiscal.fo_simples_remessa_simples_remessa")
            ],
        )

        cls.env.ref("l10n_br_fiscal.fo_compras").deductible_taxes = True
        if False:  # FIXME
            cls.move_in_compra_para_revenda = cls.init_invoice(
                "in_invoice",
                products=[cls.product_a],
                document_type=cls.env.ref("l10n_br_fiscal.document_55"),
                fiscal_operation=cls.env.ref("l10n_br_fiscal.fo_compras"),
                fiscal_operation_lines=[
                    cls.env.ref("l10n_br_fiscal.fo_compras_compras_comercializacao")
                ],
                document_serie="1",
                document_number="42",
            )

        # Account Moves With Tax Withholding
        cls.pis_tax_definition_empresa_lc.state = "expired"
        cls.cofins_tax_definition_empresa_lc.state = "expired"
        cls.pis_wh_tax_definition_empresa_lc.action_approve()
        cls.cofins_wh_tax_definition_empresa_lc.action_approve()

        if False:  # FIXME
            cls.move_out_venda_tax_withholding = cls.init_invoice(
                "out_invoice",
                products=[cls.product_a],
                document_type=cls.env.ref("l10n_br_fiscal.document_55"),
                document_serie_id=cls.empresa_lc_document_55_serie_1,
                fiscal_operation=cls.env.ref("l10n_br_fiscal.fo_venda"),
                fiscal_operation_lines=[cls.env.ref("l10n_br_fiscal.fo_venda_venda")],
            )

            cls.move_out_simples_remessa_tax_withholding = cls.init_invoice(
                "out_invoice",
                products=[cls.product_a],
                document_type=cls.env.ref("l10n_br_fiscal.document_55"),
                document_serie_id=cls.empresa_lc_document_55_serie_1,
                fiscal_operation=cls.env.ref("l10n_br_fiscal.fo_simples_remessa"),
                fiscal_operation_lines=[
                    cls.env.ref("l10n_br_fiscal.fo_simples_remessa_simples_remessa")
                ],
            )

        cls.env.ref("l10n_br_fiscal.fo_compras").deductible_taxes = True
        # cls.move_in_compra_para_revenda_tax_withholding = cls.init_invoice(
        #     "in_invoice",
        #     products=[cls.product_a],
        #     document_type=cls.env.ref("l10n_br_fiscal.document_55"),
        #     fiscal_operation=cls.env.ref("l10n_br_fiscal.fo_compras"),
        #     fiscal_operation_lines=[
        #         cls.env.ref("l10n_br_fiscal.fo_compras_compras_comercializacao")
        #     ],
        #     document_serie="1",
        #     document_number="44",
        # )

        # Set default values for the tax definitions
        cls.pis_tax_definition_empresa_lc.action_approve()
        cls.cofins_tax_definition_empresa_lc.action_approve()
        cls.pis_wh_tax_definition_empresa_lc.state = "expired"
        cls.cofins_wh_tax_definition_empresa_lc.state = "expired"

    @classmethod
    def setup_independent_company(cls, **kwargs):
        """Override to create Lucro Presumido company for tests.

        In Odoo 18+, this is called by BaseCommon.setUpClass.
        We override it to create a Lucro Presumido company.
        """
        # Get the name we want and remove it from kwargs
        company_name = kwargs.pop("name", "empresa 1 Lucro Presumido")
        cnpj = kwargs.pop("cnpj", "62.128.834/0001-34")

        # Update kwargs with Lucro Presumido configuration
        kwargs.update(
            {
                "tax_framework": "3",
                "is_industry": True,
                "industry_type": "00",
                "profit_calculation": "presumed",
                "ripi": True,
                "piscofins_id": cls.env.ref(
                    "l10n_br_fiscal.tax_pis_cofins_columativo"
                ).id,
                "icms_regulation_id": cls.env.ref(
                    "l10n_br_fiscal.tax_icms_regulation"
                ).id,
                "cnae_main_id": cls.env.ref("l10n_br_fiscal.cnae_3101200").id,
                "document_type_id": cls.env.ref("l10n_br_fiscal.document_55").id,
                "country_id": cls.env.ref("base.br").id,
                "currency_id": cls.env.ref("base.BRL").id,
            }
        )

        # Call parent - it will create company with name='company_1_data'
        company = super().setup_independent_company(**kwargs)

        # Rename the company and set additional fields
        company.name = company_name
        company.partner_id.state_id = cls.env.ref("base.state_br_sp").id
        company.partner_id.vat = cnpj

        return company

    def test_venda_fiscal_lines(self):
        self.assertEqual(
            self.move_out_venda.invoice_line_ids[0].cfop_id.name,
            "Venda de produção do estabelecimento",
        )

    def test_invoice_report_sign(self):
        """Refund taxes are negative in the invoice analysis, as the amounts"""
        refund = self.move_out_venda._reverse_moves()
        self.env.flush_all()
        for move, sign in ((self.move_out_venda, 1), (refund, -1)):
            lines = move.invoice_line_ids
            self.assertTrue(any(lines.mapped("icms_value")))
            rows = (
                self.env["account.invoice.report"]
                .with_company(move.company_id)
                .search([("move_id", "=", move.id)])
            )
            for fname in ("icms_value", "pis_value", "cofins_value"):
                self.assertAlmostEqual(
                    sum(rows.mapped(fname)), sign * sum(lines.mapped(fname)), places=2
                )

    def test_venda(self):
        product_line_vals_1 = {
            # Odoo 20.0 computes `name` from the product description
            # (description_sale/description_purchase), the product name is
            # shown through the new `label` field instead (asserted below).
            "name": "",
            "product_id": self.product_a.id,
            "account_id": self.product_a.property_account_income_id.id,
            "partner_id": self.partner_a.id,
            "product_uom_id": self.product_a.uom_id.id,
            "quantity": 1.0,
            "discount": 0.0,
            "price_unit": 1000.0,
            "price_subtotal": 1000.0,
            "price_total": 1032.5,
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -843.5,
            "debit": 0.0,
            "credit": 843.5,
            "date_maturity": False,
        }

        tax_line_vals_cofins = {
            "name": "COFINS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "COFINS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "COFINS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -30.0,
            "debit": 0.0,
            "credit": 30.0,
            "date_maturity": False,
        }

        tax_line_vals_icms = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -120.0,
            "debit": 0.0,
            "credit": 120.0,
            "date_maturity": False,
        }

        tax_line_vals_ipi = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                order="id ASC",
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search([("name", "=", "IPI Saída")], order="id desc", limit=1)
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -32.5,
            "debit": 0.0,
            "credit": 32.5,
            "date_maturity": False,
        }

        tax_line_vals_pis = {
            "name": "PIS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "PIS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search([("name", "=", "PIS Saída")], order="id desc", limit=1)
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -6.5,
            "debit": 0.0,
            "credit": 6.5,
            "date_maturity": False,
        }

        term_line_vals_1 = {
            "name": False,
            "product_id": False,
            "account_id": self.company_data["default_account_receivable"].id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 1032.5,
            "debit": 1032.5,
            "credit": 0.0,
            "date_maturity": fields.Date.from_string("2019-01-01"),
        }

        move_vals = {
            "partner_id": self.partner_a.id,
            "currency_id": self.company_data["currency"].id,
            "journal_id": self.company_data["default_journal_sale"].id,
            "date": fields.Date.from_string("2019-01-01"),
            "fiscal_position_id": False,
            "payment_reference": False,
            "invoice_payment_term_id": self.pay_terms_a.id,
            "amount_untaxed": 1000.0,
            "amount_tax": 32.5,
            "amount_total": 1032.5,
        }
        self.assertInvoiceValues(
            self.move_out_venda,
            [
                product_line_vals_1,
                tax_line_vals_cofins,
                tax_line_vals_icms,
                tax_line_vals_ipi,
                tax_line_vals_pis,
                term_line_vals_1,
            ],
            move_vals,
        )

    def test_amount_untaxed_in_currency_signed(self):
        """Check the "Tax Excluded" column of the invoice list.

        Odoo 18.0 displays amount_untaxed_in_currency_signed in that column,
        the currency twin of amount_untaxed_signed, so it must show the same
        fiscal amount as amount_untaxed and amount_untaxed_signed. It must
        not fall back on the balance of the product lines, which is net of
        the taxes included in the price (_fiscal_unsigned_amount_currency).
        """
        for move, expected in (
            (self.move_out_venda, 1000.00),
            (self.move_out_venda_with_icms_reduction, 1000.00),
            (self.move_out_simples_remessa, 0.00),
        ):
            self.assertAlmostEqual(
                move.amount_untaxed_in_currency_signed,
                expected,
                places=2,
            )
            # invoices in the company currency: both signed fields agree
            self.assertAlmostEqual(
                move.amount_untaxed_in_currency_signed,
                move.amount_untaxed_signed,
                places=2,
            )

        move_in_compra_para_revenda = self.init_invoice(
            "in_invoice",
            products=[self.product_a],
            document_type=self.env.ref("l10n_br_fiscal.document_55"),
            fiscal_operation=self.env.ref("l10n_br_fiscal.fo_compras"),
            fiscal_operation_lines=[
                self.env.ref("l10n_br_fiscal.fo_compras_compras_comercializacao")
            ],
            document_serie="1",
            document_number="42",
        )
        # same amount as amount_untaxed_signed, with the sign of the entry
        self.assertAlmostEqual(
            move_in_compra_para_revenda.amount_untaxed_in_currency_signed,
            -1000.00,
            places=2,
        )
        # Odoo 20.0 shows the product name through `label`:
        self.assertEqual(
            self.move_out_venda.invoice_line_ids[0].label,
            self.product_a.display_name,
        )

    def test_venda_in_foreign_currency_with_payment_term(self):
        """The installments are converted to the company currency, as the
        other lines of the entry."""
        move = self.init_invoice(
            "out_invoice",
            products=[self.product_a],
            currency=self.setup_other_currency("USD"),
            document_type=self.env.ref("l10n_br_fiscal.document_55"),
            document_serie_id=self.empresa_lc_document_55_serie_1,
            fiscal_operation=self.env.ref("l10n_br_fiscal.fo_venda"),
            fiscal_operation_lines=[self.env.ref("l10n_br_fiscal.fo_venda_venda")],
        )
        for payment_term in (self.pay_terms_a, self.pay_terms_b):
            move.invoice_payment_term_id = payment_term
            terms = move.line_ids.filtered(
                lambda line: line.display_type == "payment_term"
            )
            self.assertEqual(len(terms), len(payment_term.line_ids))
            self.assertAlmostEqual(
                sum(terms.mapped("amount_currency")),
                move.amount_total_in_currency_signed,
            )
            self.assertAlmostEqual(
                sum(terms.mapped("balance")), move.amount_total_signed
            )
        move.action_post()

    def test_venda_with_icms_reduction(self):
        product_line_vals_1 = {
            # Odoo 20.0 computes `name` from the product description
            # (description_sale/description_purchase), the product name is
            # shown through the new `label` field instead (asserted below).
            "name": "",
            "product_id": self.product_a.id,
            "account_id": self.product_a.property_account_income_id.id,
            "partner_id": self.partner_a.id,
            "product_uom_id": self.product_a.uom_id.id,
            "quantity": 1.0,
            "discount": 0.0,
            "price_unit": 1000.0,
            "price_subtotal": 1000.0,
            "price_total": 1032.5,
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -875.38,
            "debit": 0.0,
            "credit": 875.38,
            "date_maturity": False,
        }

        tax_line_vals_cofins = {
            "name": "COFINS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "COFINS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "COFINS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -30.0,
            "debit": 0.0,
            "credit": 30.0,
            "date_maturity": False,
        }

        tax_line_vals_icms = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": 0.0,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -88.12,
            "debit": 0.0,
            "credit": 88.12,
            "date_maturity": False,
        }

        tax_line_vals_ipi = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                order="id ASC",
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": 0.0,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search([("name", "=", "IPI Saída")], order="id desc", limit=1)
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -32.5,
            "debit": 0.0,
            "credit": 32.5,
            "date_maturity": False,
        }

        tax_line_vals_pis = {
            "name": "PIS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "PIS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": 0.0,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "PIS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -6.5,
            "debit": 0.0,
            "credit": 6.5,
            "date_maturity": False,
        }

        term_line_vals_1 = {
            "name": False,
            "product_id": False,
            "account_id": self.company_data["default_account_receivable"].id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 1032.5,
            "debit": 1032.5,
            "credit": 0.0,
            "date_maturity": fields.Date.from_string("2019-01-01"),
        }

        move_vals = {
            "partner_id": self.partner_a.id,
            "currency_id": self.company_data["currency"].id,
            "journal_id": self.company_data["default_journal_sale"].id,
            "date": fields.Date.from_string("2019-01-01"),
            "fiscal_position_id": False,
            "payment_reference": False,
            "invoice_payment_term_id": self.pay_terms_a.id,
            "amount_untaxed": 1000.0,
            "amount_tax": 32.5,
            "amount_total": 1032.5,
        }

        self.assertInvoiceValues(
            self.move_out_venda_with_icms_reduction,
            [
                product_line_vals_1,
                tax_line_vals_cofins,
                tax_line_vals_icms,
                tax_line_vals_ipi,
                tax_line_vals_pis,
                term_line_vals_1,
            ],
            move_vals,
        )
        # Odoo 20.0 shows the product name through `label`:
        self.assertEqual(
            self.move_out_venda_with_icms_reduction.invoice_line_ids[0].label,
            self.product_a.display_name,
        )

    def test_venda_with_icms_reduction_with_relief(self):
        # Testando com Alivio do ICMS
        prod_line = self.move_out_venda_with_icms_reduction.invoice_line_ids[0]
        prod_line.icms_relief_id = self.env.ref("l10n_br_fiscal.icms_relief_1")

        # Foi setado essa linha manualmente na criação do account.move.
        self.assertEqual(
            prod_line.fiscal_operation_line_id.name,
            "Venda com ICMS 12 e Redução de 26,57",
        )

        # Default indDeduzDeson = 0 (NT 2023.004): the relief (vICMSDeson)
        # is not deducted from vNF / price_total.
        # price_total deve ser vProd + vIPI = 1000.00 + 32.50 = 1032.50
        self.assertEqual(prod_line.icms_relief_type, "0")
        price_total = 1032.5

        product_line_vals_1 = {
            # Odoo 20.0 computes `name` from the product description, the
            # product name is shown through the new `label` field instead.
            "name": "",
            "product_id": self.product_a.id,
            "account_id": self.product_a.property_account_income_id.id,
            "partner_id": self.partner_a.id,
            "product_uom_id": self.product_a.uom_id.id,
            "quantity": 1.0,
            "discount": 0.0,
            "price_unit": 1000.0,
            "price_subtotal": 1000.0,
            "price_total": price_total,
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -875.38,
            "debit": 0.0,
            "credit": 875.38,
            "date_maturity": False,
        }

        tax_line_vals_cofins = {
            "name": "COFINS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "COFINS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "COFINS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -30.0,
            "debit": 0.0,
            "credit": 30.0,
            "date_maturity": False,
        }

        tax_line_vals_icms = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": 0.0,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -88.12,
            "debit": 0.0,
            "credit": 88.12,
            "date_maturity": False,
        }

        tax_line_vals_ipi = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                order="id ASC",
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": 0.0,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "IPI Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -32.5,
            "debit": 0.0,
            "credit": 32.5,
            "date_maturity": False,
        }

        tax_line_vals_pis = {
            "name": "PIS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "PIS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": 0.0,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "PIS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -6.5,
            "debit": 0.0,
            "credit": 6.5,
            "date_maturity": False,
        }

        term_line_vals_1 = {
            "name": False,
            "product_id": False,
            "account_id": self.company_data["default_account_receivable"].id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": 0.0,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 1032.5,
            "debit": 1032.5,
            "credit": 0.0,
            "date_maturity": fields.Date.from_string("2019-01-01"),
        }

        move_vals = {
            "partner_id": self.partner_a.id,
            "currency_id": self.company_data["currency"].id,
            "journal_id": self.company_data["default_journal_sale"].id,
            "date": fields.Date.from_string("2019-01-01"),
            "fiscal_position_id": False,
            "payment_reference": False,
            "invoice_payment_term_id": self.pay_terms_a.id,
            "amount_untaxed": 1000.0,
            "amount_tax": 32.5,
            "amount_total": 1032.5,
        }

        self.assertInvoiceValues(
            self.move_out_venda_with_icms_reduction,
            [
                product_line_vals_1,
                tax_line_vals_cofins,
                tax_line_vals_icms,
                tax_line_vals_ipi,
                tax_line_vals_pis,
                term_line_vals_1,
            ],
            move_vals,
        )

    def test_venda_with_icms_reduction_with_relief_deducted(self):
        # indDeduzDeson = 1 (NT 2023.004): the relief is deducted from vNF
        prod_line = self.move_out_venda_with_icms_reduction.invoice_line_ids[0]
        prod_line.icms_relief_id = self.env.ref("l10n_br_fiscal.icms_relief_1")
        prod_line.icms_relief_type = "1"

        self.assertAlmostEqual(prod_line.icms_relief_value, 36.23, places=2)
        # price_total deve ser vProd + vIPI - vICMSDeson
        # 1000.00 + 32.50 - 36.23 = 996.27
        self.assertAlmostEqual(prod_line.price_total, 996.27, places=2)
        self.assertAlmostEqual(prod_line.fiscal_amount_total, 996.27, places=2)
        self.assertAlmostEqual(
            self.move_out_venda_with_icms_reduction.amount_total, 996.27, places=2
        )

        # Back to the default: the relief is no longer deducted
        prod_line.icms_relief_type = "0"
        self.assertAlmostEqual(prod_line.price_total, 1032.5, places=2)
        self.assertAlmostEqual(prod_line.fiscal_amount_total, 1032.5, places=2)
        self.assertAlmostEqual(
            self.move_out_venda_with_icms_reduction.amount_total, 1032.5, places=2
        )

    def _init_additional_values_invoice(self):
        # freight/insurance/other fields are only injected in the line view
        # for users with these groups (and with delivery costs by line):
        self.env.user.group_ids |= self.env.ref("l10n_br_fiscal.group_user")
        self.env.user.group_ids |= self.env.ref(
            "l10n_br_account.group_line_fiscal_detail"
        )
        invoice = self.init_invoice(
            "out_invoice",
            products=[self.product_a],
            document_type=self.env.ref("l10n_br_fiscal.document_55"),
            document_serie_id=self.empresa_lc_document_55_serie_1,
            fiscal_operation=self.env.ref("l10n_br_fiscal.fo_venda"),
            fiscal_operation_lines=[self.env.ref("l10n_br_fiscal.fo_venda_venda")],
        )
        invoice.company_id.delivery_costs = "line"
        move_form = Form(invoice)
        with move_form.invoice_line_ids.edit(0) as line:
            line.freight_value = 100.0
            line.insurance_value = 100.0
            line.other_value = 100.0
        return move_form.save()

    def test_venda_additional_values_force_excluded(self):
        """Tests forced exclusion of additional values in IPI tax base."""
        fiscal_operation_line = self.env.ref("l10n_br_fiscal.fo_venda_venda")
        fiscal_operation_line.additional_values_definition = "do_not_add"
        self.addCleanup(
            setattr, fiscal_operation_line, "additional_values_definition", "tax"
        )

        invoice = self._init_additional_values_invoice()

        # Expected non-inclusive value calculation:
        # expected = price_unit * (1 + ipi_percent) + additional_values
        # expected = 1000 * (1 + 0.0325) + 300 = 1332.50
        self.assertEqual(invoice.amount_total, 1332.50)

    def test_simples_remessa(self):
        product_line_vals_1 = {
            # Odoo 20.0 computes `name` from the product description
            # (description_sale/description_purchase), the product name is
            # shown through the new `label` field instead (asserted below).
            "name": "",
            "product_id": self.product_a.id,
            "account_id": self.product_a.property_account_income_id.id,
            "partner_id": self.partner_a.id,
            "product_uom_id": self.product_a.uom_id.id,
            "quantity": 1.0,
            "discount": 0.0,
            "price_unit": 1000.0,
            "price_subtotal": 1000.0,
            "price_total": 1032.5,
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 189,
            "debit": 189,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_cofins = {
            "name": "COFINS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "COFINS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "COFINS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -30.0,
            "debit": 0.0,
            "credit": 30.0,
            "date_maturity": False,
        }

        tax_line_vals_icms = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -120.0,
            "debit": 0.0,
            "credit": 120.0,
            "date_maturity": False,
        }

        tax_line_vals_ipi = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                order="id ASC",
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "IPI Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -32.5,
            "debit": 0.0,
            "credit": 32.5,
            "date_maturity": False,
        }

        tax_line_vals_pis = {
            "name": "PIS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "PIS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "PIS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -6.5,
            "debit": 0.0,
            "credit": 6.5,
            "date_maturity": False,
        }

        # Remessa não gera financeiro, as linhas das condições de pagamento
        # devem estar zeradas!
        term_line_vals_1 = {
            "name": False,
            "product_id": False,
            "account_id": self.company_data["default_account_receivable"].id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 0,
            "debit": 0,
            "credit": 0.0,
            "date_maturity": fields.Date.from_string("2019-01-01"),
        }

        move_vals = {
            "partner_id": self.partner_a.id,
            "currency_id": self.company_data["currency"].id,
            "journal_id": self.company_data["default_journal_sale"].id,
            "date": fields.Date.from_string("2019-01-01"),
            "fiscal_position_id": False,
            "payment_reference": False,
            "invoice_payment_term_id": self.pay_terms_a.id,
            "amount_untaxed": 0.0,
            "amount_tax": 0.0,
            "amount_total": 0.0,
        }

        self.assertInvoiceValues(
            self.move_out_simples_remessa,
            [
                product_line_vals_1,
                tax_line_vals_cofins,
                tax_line_vals_icms,
                tax_line_vals_ipi,
                tax_line_vals_pis,
                term_line_vals_1,
            ],
            move_vals,
        )
        # Odoo 20.0 shows the product name through `label`:
        self.assertEqual(
            self.move_out_simples_remessa.invoice_line_ids[0].label,
            self.product_a.display_name,
        )

    def FIXME_test_compra_para_revenda(self):
        """
        Test move with deductible taxes
        """
        product_line_vals_1 = {
            "name": self.product_a.display_name,
            "product_id": self.product_a.id,
            "account_id": self.product_a.property_account_expense_id.id,
            "partner_id": self.partner_a.id,
            "product_uom_id": self.product_a.uom_id.id,
            "quantity": 1.0,
            "discount": 0.0,
            "price_unit": 1000.0,
            "price_subtotal": 1000.0,
            "price_total": 1032.5,
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 1032.5,
            "debit": 1032.5,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_cofins = {
            "name": "COFINS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "COFINS a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "COFINS Entrada"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 30.0,
            "debit": 30.0,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_cofins_comp = {
            "name": "COFINS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "COFINS s/ Vendas"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "COFINS Entrada Dedutível"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -30.0,
            "debit": 0.0,
            "credit": 30.0,
            "date_maturity": False,
        }

        tax_line_vals_icms = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Entrada"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 120.0,
            "debit": 120.0,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_icms_comp = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS s/ Vendas"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Entrada Dedutível"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -120.0,
            "debit": 0.0,
            "credit": 120.0,
            "date_maturity": False,
        }

        tax_line_vals_ipi = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "IPI Entrada"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 32.5,
            "debit": 32.5,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_ipi_comp = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI s/ Vendas"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "IPI Entrada Dedutível"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -32.5,
            "debit": 0.0,
            "credit": 32.5,
            "date_maturity": False,
        }

        tax_line_vals_pis = {
            "name": "PIS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "PIS a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "PIS Entrada"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 6.5,
            "debit": 6.5,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_pis_comp = {
            "name": "PIS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "PIS s/ Vendas"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "PIS Entrada Dedutível"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -6.5,
            "debit": 0.0,
            "credit": 6.5,
            "date_maturity": False,
        }

        term_line_vals_1 = {
            "name": "42/1-1",
            "product_id": False,
            "account_id": self.company_data["default_account_payable"].id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -1032.5,
            "debit": 0.0,
            "credit": 1032.5,
            "date_maturity": fields.Date.from_string("2019-01-01"),
        }

        move_vals = {
            "partner_id": self.partner_a.id,
            "currency_id": self.company_data["currency"].id,
            "journal_id": self.company_data["default_journal_purchase"].id,
            "date": fields.Date.from_string("2019-01-31"),
            "fiscal_position_id": False,
            "payment_reference": False,
            "invoice_payment_term_id": self.pay_terms_a.id,
            "amount_untaxed": 1000.0,
            "amount_tax": 32.5,
            "amount_total": 1032.5,
        }

        self.assertInvoiceValues(
            self.move_in_compra_para_revenda,
            [
                product_line_vals_1,
                tax_line_vals_cofins_comp,
                tax_line_vals_cofins,
                tax_line_vals_icms_comp,
                tax_line_vals_icms,
                tax_line_vals_ipi_comp,
                tax_line_vals_ipi,
                tax_line_vals_pis_comp,
                tax_line_vals_pis,
                term_line_vals_1,
            ],
            move_vals,
        )

    def test_venda_fiscal_document_move_link(self):
        fiscal_doc_id = self.move_out_venda.fiscal_document_id
        self.assertEqual(fiscal_doc_id.move_count, 1)
        view_type = "account.action_move_out_invoice_type"
        action = self.env["ir.actions.act_window"]._for_xml_id(view_type)
        res = self.move_out_venda.action_view_invoice()
        self.assertEqual(res["id"], action["id"])

    # TODO test effect of ind_final?
    # ver aqui https://github.com/OCA/l10n-brazil/pull/2347#issuecomment-1548345563

    # Tax Withholding Tests
    def FIXME_test_venda_tax_withholding(self):
        product_line_vals_1 = {
            "name": self.product_a.display_name,
            "product_id": self.product_a.id,
            "account_id": self.product_a.property_account_income_id.id,
            "partner_id": self.partner_a.id,
            "product_uom_id": self.product_a.uom_id.id,
            "quantity": 1.0,
            "discount": 0.0,
            "price_unit": 1000.0,
            "price_subtotal": 1000.0,
            "price_total": 1032.5,
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -880.0,
            "debit": 0.0,
            "credit": 880.0,
            "date_maturity": False,
        }

        tax_line_vals_cofins = {
            "name": "COFINS WH Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "COFINS a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "COFINS WH Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 30.0,
            "debit": 30.0,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_icms = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -120.0,
            "debit": 0.0,
            "credit": 120.0,
            "date_maturity": False,
        }

        tax_line_vals_ipi = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                order="id ASC",
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "IPI Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -32.5,
            "debit": 0.0,
            "credit": 32.5,
            "date_maturity": False,
        }

        tax_line_vals_pis = {
            "name": "PIS WH Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "PIS a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "PIS WH Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 6.5,
            "debit": 6.5,
            "credit": 0.0,
            "date_maturity": False,
        }

        term_line_vals_1 = {
            "name": False,
            "product_id": False,
            "account_id": self.company_data["default_account_receivable"].id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 996,
            "debit": 996,
            "credit": 0.0,
            "date_maturity": fields.Date.from_string("2019-01-01"),
        }

        move_vals = {
            "partner_id": self.partner_a.id,
            "currency_id": self.company_data["currency"].id,
            "journal_id": self.company_data["default_journal_sale"].id,
            "date": fields.Date.from_string("2019-01-01"),
            "fiscal_position_id": False,
            "payment_reference": False,
            "invoice_payment_term_id": self.pay_terms_a.id,
            "amount_untaxed": 1000.0,
            "amount_tax": 32.5,
            "amount_total": 996,
        }

        self.assertInvoiceValues(
            self.move_out_venda_tax_withholding,
            [
                product_line_vals_1,
                tax_line_vals_cofins,
                tax_line_vals_icms,
                tax_line_vals_ipi,
                tax_line_vals_pis,
                term_line_vals_1,
            ],
            move_vals,
        )

    def FIXME_test_simples_remessa_tax_withholding(self):
        product_line_vals_1 = {
            "name": self.product_a.display_name,
            "product_id": self.product_a.id,
            "account_id": self.product_a.property_account_income_id.id,
            "partner_id": self.partner_a.id,
            "product_uom_id": self.product_a.uom_id.id,
            "quantity": 1.0,
            "discount": 0.0,
            "price_unit": 1000.0,
            "price_subtotal": 1000.0,
            "price_total": 1032.5,
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 116,
            "debit": 116,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_cofins = {
            "name": "COFINS WH Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "COFINS a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "COFINS WH Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 30.0,
            "debit": 30.0,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_icms = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -120.0,
            "debit": 0.0,
            "credit": 120.0,
            "date_maturity": False,
        }

        tax_line_vals_ipi = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                order="id ASC",
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "IPI Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -32.5,
            "debit": 0.0,
            "credit": 32.5,
            "date_maturity": False,
        }

        tax_line_vals_pis = {
            "name": "PIS WH Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "PIS a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "PIS WH Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 6.5,
            "debit": 6.5,
            "credit": 0.0,
            "date_maturity": False,
        }

        term_line_vals_1 = {
            "name": False,
            "product_id": False,
            "account_id": self.company_data["default_account_receivable"].id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 0.0,
            "debit": 0.0,
            "credit": 0.0,
            "date_maturity": fields.Date.from_string("2019-01-01"),
        }

        move_vals = {
            "partner_id": self.partner_a.id,
            "currency_id": self.company_data["currency"].id,
            "journal_id": self.company_data["default_journal_sale"].id,
            "date": fields.Date.from_string("2019-01-01"),
            "fiscal_position_id": False,
            "payment_reference": False,
            "invoice_payment_term_id": self.pay_terms_a.id,
            "amount_untaxed": 0.0,
            "amount_tax": 0.0,
            "amount_total": 0.0,
        }

        self.assertInvoiceValues(
            self.move_out_simples_remessa_tax_withholding,
            [
                product_line_vals_1,
                tax_line_vals_cofins,
                tax_line_vals_icms,
                tax_line_vals_ipi,
                tax_line_vals_pis,
                term_line_vals_1,
            ],
            move_vals,
        )

    def TODO_test_compra_para_revenda_tax_withholding(self):
        """
        Test move with deductible taxes and tax withholding
        """
        product_line_vals_1 = {
            "name": self.product_a.display_name,
            "product_id": self.product_a.id,
            "account_id": self.product_a.property_account_expense_id.id,
            "partner_id": self.partner_a.id,
            "product_uom_id": self.product_a.uom_id.id,
            "quantity": 1.0,
            "discount": 0.0,
            "price_unit": 1000.0,
            "price_subtotal": 1000.0,
            "price_total": 1032.5,
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 1032.5,
            "debit": 1032.5,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_cofins = {
            "name": "COFINS WH Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "COFINS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "COFINS WH Entrada"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -30.0,
            "debit": 0.0,
            "credit": 30.0,
            "date_maturity": False,
        }

        tax_line_vals_icms = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Entrada"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 120.0,
            "debit": 120.0,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_icms_comp = {
            "name": "ICMS Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS s/ Vendas"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "ICMS Entrada Dedutível"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -120.0,
            "debit": 0.0,
            "credit": 120.0,
            "date_maturity": False,
        }

        tax_line_vals_ipi = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI a Compensar"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "IPI Entrada"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": 32.5,
            "debit": 32.5,
            "credit": 0.0,
            "date_maturity": False,
        }

        tax_line_vals_ipi_comp = {
            "name": "IPI Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "IPI s/ Vendas"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "IPI Entrada Dedutível"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -32.5,
            "debit": 0.0,
            "credit": 32.5,
            "date_maturity": False,
        }

        tax_line_vals_pis = {
            "name": "PIS WH Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "PIS a Recolher"),
                    ("company_ids", "in", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": self.env["account.tax"]
            .search(
                [
                    ("name", "=", "PIS WH Entrada"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                order="id desc",
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -6.5,
            "debit": 0.0,
            "credit": 6.5,
            "date_maturity": False,
        }

        term_line_vals_1 = {
            "name": "44/1-1",
            "product_id": False,
            "account_id": self.company_data["default_account_payable"].id,
            "partner_id": self.partner_a.id,
            "product_uom_id": False,
            "quantity": False,
            "discount": 0.0,
            "price_unit": 0.0,
            "price_subtotal": 0.0,
            "price_total": 0.0,
            "tax_ids": [],
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -996,
            "debit": 0.0,
            "credit": 996,
            "date_maturity": fields.Date.from_string("2019-01-01"),
        }

        move_vals = {
            "partner_id": self.partner_a.id,
            "currency_id": self.company_data["currency"].id,
            "journal_id": self.company_data["default_journal_purchase"].id,
            "date": fields.Date.from_string("2019-01-31"),
            "fiscal_position_id": False,
            "payment_reference": False,
            "invoice_payment_term_id": self.pay_terms_a.id,
            "amount_untaxed": 1000.0,
            "amount_tax": 32.5,
            "amount_total": 996,
        }

        self.assertInvoiceValues(
            self.move_in_compra_para_revenda_tax_withholding,
            [
                product_line_vals_1,
                tax_line_vals_cofins,
                tax_line_vals_icms_comp,
                tax_line_vals_icms,
                tax_line_vals_ipi_comp,
                tax_line_vals_ipi,
                tax_line_vals_pis,
                term_line_vals_1,
            ],
            move_vals,
        )

    def TODO_test_composite_move(self):
        # first we make a few assertions about an existing vendor bill:
        self.assertEqual(len(self.move_in_compra_para_revenda.invoice_line_ids), 1)
        self.assertEqual(len(self.move_in_compra_para_revenda.line_ids), 10)
        self.assertEqual(self.move_in_compra_para_revenda.amount_total, 1032.5)

        self.assertEqual(len(self.move_in_compra_para_revenda.fiscal_document_ids), 1)
        self.assertEqual(
            self.move_in_compra_para_revenda.open_fiscal_document()["res_id"],
            self.move_in_compra_para_revenda.fiscal_document_id.id,
        )

        # now we create a dumb fiscal document we will import in our vendor bill:
        fiscal_doc_to_import = self.env["l10n_br_fiscal.document"].create(
            {
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_compras").id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "document_serie": 1,
                "document_number": 123,
                "issuer": "partner",
                "partner_id": self.partner_a.id,
                "fiscal_operation_type": "in",
            }
        )

        fiscal_doc_line_to_import = self.env["l10n_br_fiscal.document.line"].create(
            {
                "document_id": fiscal_doc_to_import.id,
                "name": "Purchase Test",
                "product_id": self.product_a.id,
                "fiscal_operation_type": "in",
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_compras").id,
                "fiscal_operation_line_id": self.env.ref(
                    "l10n_br_fiscal.fo_compras_compras"
                ).id,
            }
        )

        # let's import it:
        self.move_in_compra_para_revenda.fiscal_document_id = fiscal_doc_to_import
        self.move_in_compra_para_revenda.button_import_fiscal_document()

        # now a few assertions to check if it has been properly imported:
        self.assertEqual(len(self.move_in_compra_para_revenda.invoice_line_ids), 2)
        self.assertEqual(
            self.move_in_compra_para_revenda.invoice_line_ids[
                1
            ].fiscal_document_line_id.product_id,
            self.product_a,
        )

        self.assertEqual(len(self.move_in_compra_para_revenda.fiscal_document_ids), 2)
        self.assertIn(
            str(fiscal_doc_to_import.id),
            str(self.move_in_compra_para_revenda.open_fiscal_document()["domain"]),
        )
        self.assertIn(
            str(self.move_in_compra_para_revenda.fiscal_document_id.id),
            str(self.move_in_compra_para_revenda.open_fiscal_document()["domain"]),
        )

        invoice_lines = sorted(
            self.move_in_compra_para_revenda.invoice_line_ids, key=lambda item: item.id
        )
        self.assertEqual(
            fiscal_doc_to_import.id,
            invoice_lines[1].fiscal_document_line_id.document_id.id,
        )
        self.assertEqual(len(self.move_in_compra_para_revenda.line_ids), 11)
        self.assertEqual(self.move_in_compra_para_revenda.amount_total, 2065.0)

    def test_simples_remessa_with_deductible_taxes(self):
        """Remessa without financial movement, with deductible taxes.

        In this chart every tax has an "X Saída"/"X Saída Dedutível" pair: with
        ``deductible_taxes`` checked on the operation, the line ``tax_ids``
        gains the deductible account.tax, whose repartition is -100%. The two
        tax lines of each pair cancel out, so the product line has to post
        zero — without that the ``create`` raises "The entry is not balanced.".
        """
        operation = self.env.ref("l10n_br_fiscal.fo_simples_remessa")
        operation.with_company(self.company_data["company"]).deductible_taxes = True

        move = self.init_invoice(
            "out_invoice",
            products=[self.product_a],
            document_type=self.env.ref("l10n_br_fiscal.document_55"),
            document_serie_id=self.empresa_lc_document_55_serie_1,
            fiscal_operation=operation,
            fiscal_operation_lines=[
                self.env.ref("l10n_br_fiscal.fo_simples_remessa_simples_remessa")
            ],
        )
        product_line = move.invoice_line_ids.filtered(lambda line: line.product_id)

        # Premises of the case: CFOP without movement and the deductible pair
        # present in tax_ids.
        self.assertFalse(
            product_line.cfop_id.finance_move, "o CFOP da remessa não movimenta"
        )
        self.assertTrue(
            product_line.tax_ids.filtered("deductible"),
            "o caso precisa do imposto dedutível no tax_ids",
        )
        self.assertAlmostEqual(
            sum(move.line_ids.mapped("balance")),
            0.0,
            places=2,
            msg="as tax lines do par dedutível devem se anular",
        )

        # The pair cancels out in the tax lines: the product line posts nothing.
        tax_lines = move.line_ids.filtered(lambda line: line.display_type == "tax")
        self.assertTrue(tax_lines, "o caso precisa das tax lines do par")
        for tax_line in tax_lines:
            self.assertIn(
                tax_line.tax_line_id,
                product_line.tax_ids,
                "a tax line tem de vir de um tax_ids da linha de produto",
            )
        self.assertAlmostEqual(move.amount_total, 0.0, places=2)
        self.assertAlmostEqual(product_line.balance, 0.0, places=2)
