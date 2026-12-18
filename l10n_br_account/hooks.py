# Copyright (C) 2019 - Raphaël Valyi Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html


def post_init_hook(env):
    """Allow to use demo main_company for Brazilian fiscal operations"""

    br_demo_companies = []
    demo_simple = env.ref(
        "l10n_br_base.empresa_simples_nacional", raise_if_not_found=False
    )
    if demo_simple:
        demo_simple.chart_template = "generic_coa"  # "br_oca_simple"
        br_demo_companies.append(demo_simple)
    demo_lp = env.ref("l10n_br_base.empresa_lucro_presumido", raise_if_not_found=False)
    if demo_lp:
        demo_lp.chart_template = "br_oca_generic"
        br_demo_companies.append(demo_lp)

    for company in env["res.company"].with_context(active_test=False).search([]):
        if "br_oca" in env["account.chart.template"]._get_parent_template(
            company.chart_template
        ):
            if company in br_demo_companies:
                # fallback to generic_coa to make tests pass
                # FIXME tests should not depend on demo companies anymore!
                env["account.chart.template"].try_loading(
                    "generic_coa", company, install_demo=True
                )
                env["account.chart.template"].load_fiscal_taxes([company])
                company.currency_id = env.ref("base.BRL")

    if env.ref("base.module_l10n_br_account").demo:
        main_company = env.ref("base.main_company", raise_if_not_found=False)
        if main_company:
            # Set the company in Brazil BEFORE loading the fiscal taxes:
            # account.tax.country_id is a stored computed field (depends only
            # on company_id), so a tax keeps the country the company had at
            # creation time. Loading the taxes while the demo company is
            # still American would leave them with country_id = United
            # States and break account.move._validate_taxes_country (#5602).
            # account_fiscal_country_id has to be set explicitly: it is a
            # stored computed field that only takes company.country_id when
            # empty, and the demo company already has it set to the US.
            main_company.account_fiscal_country_id = env.ref("base.br").id
            main_company.country_id = env.ref("base.br").id
            main_company.state_id = env.ref("base.state_br_sp").id
            env["account.chart.template"].load_fiscal_taxes([main_company])
            # The taxes created earlier by the generic chart of accounts (and
            # their tax groups) still have the country the company had then.
            # Move them to Brazil as well, or any demo entry using them, such
            # as the expenses of project_hr_expense, breaks
            # account.move._validate_taxes_country (#5831).
            brazil = env.ref("base.br")
            foreign_taxes = (
                env["account.tax"]
                .with_context(active_test=False)
                .search(
                    [
                        ("company_id", "=", main_company.id),
                        ("country_id", "!=", brazil.id),
                    ]
                )
            )
            foreign_taxes.tax_group_id.filtered(
                lambda group: group.country_id != brazil
            ).country_id = brazil
            foreign_taxes.country_id = brazil
