# Copyright (C) 2020  Renato Lima - Akretion <renato.lima@akretion.com.br>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo.addons.l10n_br_fiscal.tools import set_journal_in_fiscal_operation


def post_init_hook(env):
    if env.ref("base.module_l10n_br_sale").demo:
        sale_orders = env["sale.order"].search(
            [("company_id", "!=", env.ref("base.main_company").id)]
        )

        for order in sale_orders:
            defaults = order.with_user(user=order.user_id.id).default_get(order._fields)
            # Keep the operation of the order out of the write: writing it, even
            # with the same value, makes the lines map their operation line
            # again and drops the one given in the demo data.
            defaults.pop("fiscal_operation_id", None)
            defaults["name"] = order.name
            order.write(defaults)

        # Load COA Fiscal Operation properties
        sale_set_journal_in_fiscal_operation(env)


def sale_set_journal_in_fiscal_operation(env):
    if env.ref("base.module_l10n_br_sale").demo:
        # Create or Inform Fiscal Operation in Journal for Property of Companies
        # Load COA Fiscal Operation properties
        company = env.ref(
            "l10n_br_base.empresa_simples_nacional", raise_if_not_found=False
        )
        # COA Simple Fiscal Operation properties
        if company and env["ir.module.module"].search_count(
            [
                ("name", "=", "l10n_br_coa_simple"),
                ("state", "=", "installed"),
            ]
        ):
            # Load Fiscal Operation Main Company
            set_journal_in_fiscal_operation(
                env.cr,
                env.ref("base.main_company"),
                [
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_venda",
                        "journal": "l10n_br_coa_simple.sale_journal_main_company",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_bonificacao",
                        "journal": "l10n_br_coa_simple.sale_journal_main_company",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_devolucao_venda",
                        "journal": "l10n_br_coa_simple.sale_journal_main_company",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_simples_remessa",
                        "journal": "l10n_br_coa_simple.sale_journal_main_company",
                    },
                ],
            )

            set_journal_in_fiscal_operation(
                env.cr,
                company,
                [
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_venda",
                        "journal": "l10n_br_coa_simple.sale_journal_empresa_sn",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_bonificacao",
                        "journal": "l10n_br_coa_simple.sale_journal_empresa_sn",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_devolucao_venda",
                        "journal": "l10n_br_coa_simple.sale_journal_empresa_sn",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_simples_remessa",
                        "journal": "l10n_br_coa_simple.sale_journal_empresa_sn",
                    },
                ],
            )

        company_lc = env.ref(
            "l10n_br_base.empresa_lucro_presumido", raise_if_not_found=False
        )

        # COA Generic Fiscal Operation properties
        if company_lc and env["ir.module.module"].search_count(
            [
                ("name", "=", "l10n_br_coa_generic"),
                ("state", "=", "installed"),
            ]
        ):
            set_journal_in_fiscal_operation(
                env.cr,
                company_lc,
                [
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_venda",
                        "journal": "l10n_br_coa_generic.sale_journal_empresa_lp",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_bonificacao",
                        "journal": "l10n_br_coa_generic.sale_journal_empresa_lp",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_devolucao_venda",
                        "journal": "l10n_br_coa_generic.sale_journal_empresa_lp",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_simples_remessa",
                        "journal": "l10n_br_coa_generic.sale_journal_empresa_lp",
                    },
                ],
            )

        company_lr = env.ref(
            "l10n_br_base.empresa_lucro_real", raise_if_not_found=False
        )

        # COA Generic Fiscal Operation properties
        if company_lr and env["ir.module.module"].search_count(
            [
                ("name", "=", "l10n_br_coa_generic"),
                ("state", "=", "installed"),
            ]
        ):
            set_journal_in_fiscal_operation(
                env.cr,
                company_lr,
                [
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_venda",
                        "journal": "l10n_br_coa_generic.sale_journal_empresa_lr",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_bonificacao",
                        "journal": "l10n_br_coa_generic.sale_journal_empresa_lr",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_devolucao_venda",
                        "journal": "l10n_br_coa_generic.sale_journal_empresa_lr",
                    },
                    {
                        "fiscal_operation": "l10n_br_fiscal.fo_simples_remessa",
                        "journal": "l10n_br_coa_generic.sale_journal_empresa_lr",
                    },
                ],
            )
