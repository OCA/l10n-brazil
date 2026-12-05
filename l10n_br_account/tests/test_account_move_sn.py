# Copyright 2023 - TODAY Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# Copyright 2023 Engenere - Antônio S. Pereira Neto <neto@engenere.one>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import logging

from odoo import Command, fields
from odoo.tests.common import tagged

from .common import AccountMoveBRCommon

_logger = logging.getLogger(__name__)


@tagged("post_install", "-at_install")
class AccountMoveSimpleNacional(AccountMoveBRCommon):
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

        cls.icms_tax_definition_empresa_simples_nacional = cls.env[
            "l10n_br_fiscal.tax.definition"
        ].create(
            {
                "company_id": cls.company_data["company"].id,
                "tax_group_id": cls.env.ref("l10n_br_fiscal.tax_group_icmssn").id,
                "is_taxed": True,
                "is_debit_credit": True,
                "custom_tax": True,
                "tax_id": cls.env.ref("l10n_br_fiscal.tax_icms_sn_com_credito").id,
                "cst_id": cls.env.ref("l10n_br_fiscal.cst_icmssn_101").id,
                "state": "approved",
            }
        )

        cls.empresa_sn_document_55_serie_1 = cls.env[
            "l10n_br_fiscal.document.serie"
        ].create(
            {
                "code": "1",
                "name": "Série 1",
                "document_type_id": cls.env.ref("l10n_br_fiscal.document_55").id,
                "company_id": cls.company_data["company"].id,
                "active": True,
            }
        )
        cls.move_out_revenda = cls.init_invoice(
            "out_invoice",
            products=[cls.product_a],
            document_type=cls.env.ref("l10n_br_fiscal.document_55"),
            document_serie_id=cls.empresa_sn_document_55_serie_1,
            fiscal_operation=cls.env.ref("l10n_br_fiscal.fo_venda"),
            fiscal_operation_lines=[cls.env.ref("l10n_br_fiscal.fo_venda_revenda")],
        )

    @classmethod
    def setup_independent_company(cls, **kwargs):
        """Override to create Simples Nacional company for tests.

        In Odoo 18+, this is called by BaseCommon.setUpClass.
        We override it to create a Simples Nacional company.
        """
        # Get the name we want and remove it from kwargs
        # The parent has name='company_1_data' hardcoded
        company_name = kwargs.pop("name", "empresa 1 Simples Nacional")

        # Update kwargs with Simples Nacional configuration
        kwargs.update(
            {
                "tax_framework": "1",
                "is_industry": True,
                "coefficient_r": False,
                "ripi": True,
                "piscofins_id": cls.env.ref(
                    "l10n_br_fiscal.tax_pis_cofins_simples_nacional"
                ).id,
                "tax_ipi_id": cls.env.ref("l10n_br_fiscal.tax_ipi_outros").id,
                "tax_icms_id": cls.env.ref("l10n_br_fiscal.tax_icms_sn_com_credito").id,
                "cnae_main_id": cls.env.ref("l10n_br_fiscal.cnae_3101200").id,
                "document_type_id": cls.env.ref("l10n_br_fiscal.document_55").id,
                "annual_revenue": 815000.0,
                "country_id": cls.env.ref("base.br").id,
                "currency_id": cls.env.ref("base.BRL").id,
            }
        )

        # Call parent - it will create company with name='company_1_data'
        company = super().setup_independent_company(**kwargs)

        # Rename the company to our desired name
        company.name = company_name

        return company

    def test_company_sn_config(self):
        company_sn = self.company_data["company"]
        # Imposto quando é venda de fabricação própria (Venda)
        annexes = company_sn.simplified_tax_ids.with_context(
            simplified_tax_company_id=company_sn.id
        )
        industry_sn_taxes = annexes.filtered(lambda t: t.name == "Anexo 2 - Indústria")
        self.assertAlmostEqual(industry_sn_taxes.current_effective_tax, 8.44, places=2)
        self.assertEqual(industry_sn_taxes.current_range_id.name, "Faixa 4")
        self.assertAlmostEqual(industry_sn_taxes.tax_icms_percent, 2.70, places=2)
        # Impostos quando é comercialização (Revenda)
        commerce_sn_taxes = annexes.filtered(lambda t: t.name == "Anexo 1 - Comércio")
        self.assertAlmostEqual(commerce_sn_taxes.current_effective_tax, 7.94, places=2)
        self.assertEqual(commerce_sn_taxes.current_range_id.name, "Faixa 4")
        self.assertAlmostEqual(commerce_sn_taxes.tax_icms_percent, 2.66, places=2)

    def test_revenda_fiscal_lines(self):
        self.assertEqual(
            self.move_out_revenda.invoice_line_ids[0].cfop_id.name,
            "Venda de mercadoria adquirida ou recebida de terceiros",
        )
        self.assertEqual(
            self.move_out_revenda.invoice_line_ids[0].icmssn_tax_id,
            self.env.ref("l10n_br_fiscal.tax_icms_sn_com_credito"),
        )
        self.assertEqual(
            self.move_out_revenda.invoice_line_ids[0].icms_cst_id,
            self.env.ref("l10n_br_fiscal.cst_icmssn_101"),
        )
        self.assertEqual(
            self.move_out_revenda.invoice_line_ids[0].icmssn_percent, 2.6597
        )
        self.assertEqual(
            self.move_out_revenda.invoice_line_ids[0].icmssn_range_id,
            self.env.ref("l10n_br_fiscal.simplefied_tax_anexo1_range4"),
        )

    def test_revenda(self):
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
            "price_total": 1000.0,
            "tax_line_id": False,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -973.4,
            "debit": 0.0,
            "credit": 973.4,
            "date_maturity": False,
        }

        tax_line_vals_icms = {
            "name": "ICMS SN Saída",
            "product_id": False,
            "account_id": self.env["account.account"]
            .search(
                [
                    ("name", "=", "ICMS SN a Recolher"),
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
                    ("name", "=", "ICMS SN Saída"),
                    ("company_id", "=", self.company_data["company"].id),
                ],
                limit=1,
            )
            .id,
            "currency_id": self.company_data["currency"].id,
            "amount_currency": -26.6,
            "debit": 0.0,
            "credit": 26.6,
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
            "amount_currency": 1000.0,
            "debit": 1000.0,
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
            "amount_tax": 0.0,
            "amount_total": 1000.0,
        }

        self.assertInvoiceValues(
            self.move_out_revenda,
            [
                product_line_vals_1,
                tax_line_vals_icms,
                term_line_vals_1,
            ],
            move_vals,
        )

    def _remessa_invoice(self, payment_term=None, deductible_taxes=False):
        """Fatura de remessa: CFOP sem movimento financeiro.

        O tributo fica no documento fiscal (``fiscal_tax_ids``) e pode não ter
        contrapartida em ``account.tax``: sem ela não existe tax line, e o
        valor que a linha de produto lança não é compensado por nada.
        """
        operation = self.env.ref("l10n_br_fiscal.fo_simples_remessa")
        operation.with_company(self.env.company).deductible_taxes = deductible_taxes
        return self.init_invoice(
            "out_invoice",
            products=[self.product_a],
            document_type=self.env.ref("l10n_br_fiscal.document_55"),
            document_serie_id=self.empresa_sn_document_55_serie_1,
            fiscal_operation=operation,
            fiscal_operation_lines=[
                self.env.ref("l10n_br_fiscal.fo_simples_remessa_simples_remessa")
            ],
            payment_term=payment_term,
        )

    def _payment_term_two_installments(self):
        """Prazo em duas parcelas, criado no teste (não depende de demo data).

        É o que impede o fallback de ``needed_terms`` de rodar: o dicionário
        deixa de ser vazio, mesmo com todas as parcelas em 0,00.
        """
        return self.env["account.payment.term"].create(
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

    def test_remessa_without_account_tax_stays_balanced(self):
        """Remessa + condição de pagamento, sem imposto contábil na linha.

        Regressão de "The entry is not balanced.": em CFOP sem movimento
        financeiro, ``_fiscal_unsigned_amount_currency()`` levava o imposto
        incluído no preço para a linha de produto (``amount_tax_included``),
        mas só existe tax line para compensar quando o tributo fiscal vira
        ``account.tax``. Sem ela o valor ficava fantasma, e a condição de
        pagamento fechava o cerco: as parcelas valem 0,00 e o fallback de
        ``_compute_needed_terms`` deixa de rodar.
        """
        move = self._remessa_invoice(
            payment_term=self._payment_term_two_installments(),
            deductible_taxes=False,
        )
        product_line = move.invoice_line_ids.filtered(lambda line: line.product_id)
        # Premissas do caso.
        self.assertFalse(
            product_line.cfop_id.finance_move, "o CFOP da remessa não movimenta"
        )
        self.assertTrue(product_line.tax_ids, "a remessa começa com imposto contábil")
        self.assertTrue(
            not product_line.currency_id.is_zero(product_line.amount_tax_included),
            "o caso precisa de imposto incluído no preço para haver o que lançar",
        )
        self.assertTrue(move.needed_terms, "o prazo gerou parcelas")

        # Sem a definição de imposto que mapeia o tributo incluído no preço
        # para uma account.tax, a linha fica sem imposto contábil — e é aí que
        # o `create`/`write` do lançamento estourava.
        product_line.write({"tax_ids": [Command.clear()]})

        self.assertFalse(product_line.tax_ids)
        self.assertFalse(
            move.line_ids.filtered(lambda line: line.display_type == "tax"),
            "sem imposto contábil não há tax line",
        )
        # Documento sem movimento financeiro não lança nada, e fecha em zero.
        self.assertAlmostEqual(move.amount_total, 0.0, places=2)
        for line in move.line_ids:
            self.assertAlmostEqual(
                line.balance,
                0.0,
                places=2,
                msg=f"linha {line.display_type} com balance {line.balance}",
            )

    def test_sale_keeps_the_fiscal_tax_out_of_the_product_line(self):
        """Controle: onde há imposto contábil, a linha de produto continua
        levando o total menos os impostos (tax line compensando).

        O novo ``not self.tax_ids`` vale só para CFOP sem movimento financeiro;
        a venda (CFOP com ``finance_move``) segue no ramo do total.
        """
        move = self.move_out_revenda
        product_line = move.invoice_line_ids.filtered(lambda line: line.product_id)
        self.assertTrue(product_line.tax_ids, "a venda tem imposto contábil")
        self.assertTrue(
            move.line_ids.filtered(lambda line: line.display_type == "tax"),
            "a venda gera tax line",
        )
        self.assertAlmostEqual(
            product_line._fiscal_unsigned_amount_currency(),
            product_line.fiscal_amount_total
            - product_line.amount_tax_included
            - product_line.amount_tax_not_included,
            places=2,
            msg="o total menos os impostos deixou de ser lançado na linha",
        )
        self.assertAlmostEqual(sum(move.line_ids.mapped("balance")), 0.0, places=2)
