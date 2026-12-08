# Copyright 2026 - TODAY Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.addons.l10n_br_account.tests.common import load_demo_company_chart
from odoo.addons.l10n_br_base.tests.tools import load_fixture_files
from odoo.addons.l10n_br_fiscal.tests.tools import load_fiscal_fixture_files


def load_account_nfe_fixture_files(env):
    """Load the demo data required by l10n_br_account_nfe tests as fixtures.

    This allows tests to run without depending on demo data being installed.
    Odoo 19 installs no demo data by default, so the tests load the demo
    companies, the fiscal data and the NF-e demo documents they rely on.
    """
    # already loaded (demo database or a previous test class): nothing to do
    if env.ref(
        "l10n_br_nfe.demo_nfce_same_state", raise_if_not_found=False
    ) and env.ref("l10n_br_base.empresa_lucro_presumido", raise_if_not_found=False):
        return

    # the products of the core demo data first: the tests rely on the demo
    # prices (e.g. product_product_5 at 147.0), and load_fiscal_fixture_files
    # would create empty products instead
    if not env.ref("product.product_product_10", raise_if_not_found=False):
        load_fixture_files(
            env,
            "product",
            file_names=[
                "data/product_attribute_demo.xml",
                "data/product_category_demo.xml",
                "data/product_demo.xml",
            ],
        )

    # Base + fiscal demo data (partners, companies, products, operations...)
    load_fiscal_fixture_files(env)

    # l10n_br_nfe fiscal document demo data (demo_nfce_same_state etc.)
    load_fixture_files(
        env,
        "l10n_br_nfe",
        file_names=[
            "company_demo.xml",
            "fiscal_document_demo.xml",
        ],
    )

    # l10n_br_account_nfe own demo data (payment terms, journals, payment modes)
    load_fixture_files(
        env,
        "l10n_br_account_nfe",
        file_names=[
            "account_invoice_sn_demo.xml",
        ],
    )

    # the demo companies have no chart of accounts without demo data: the
    # invoices of the tests need journals and the account taxes of the fiscal
    # taxes
    load_demo_company_chart(env)
