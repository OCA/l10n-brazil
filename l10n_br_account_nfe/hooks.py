# Copyright (C) 2022-Today - Engenere (<https://engenere.one>).
# @author Antônio S. Pereira Neto <neto@engenere.one>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import Command, tools


def post_init_hook(env):
    load_simples_nacional_demo(env)


def load_simples_nacional_demo(env):
    """
    Load demo data for company 'Simples Nacional' with
    default user company set to this company.
    """

    # Load XML file with demo data (payment terms, journals, payment modes).
    company_sn = env.ref(
        "l10n_br_base.empresa_simples_nacional", raise_if_not_found=False
    )
    # Without a chart of accounts (l10n_br_coa_simple) the company has no
    # journal for the demo invoices. 18.0 stores the chart as the
    # `chart_template` selection (a template code string), not an m2o.
    if company_sn and company_sn.chart_template:
        # Allow all companies for OdooBot user and set default user company
        companies = env["res.company"].search([])
        env.user.company_ids = [Command.set(companies.ids)]
        env.user.company_id = company_sn

        tools.convert_file(
            env,
            "l10n_br_account_nfe",
            "demo/account_invoice_sn_demo.xml",
            None,
            mode="init",
            noupdate=True,
            kind="demo",
        )

    # back to the main company as the next modules to be installed
    # expect this to be the default company.
    env.user.company_id = env.ref("base.main_company")
