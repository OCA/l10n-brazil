# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

import base64

from erpbrasil.assinatura import misc

from odoo.tools import BinaryBytes

from odoo.addons.l10n_br_base.tests.tools import load_fixture_files
from odoo.addons.l10n_br_fiscal.tests.tools import load_fiscal_fixture_files


def load_nfse_nacional_fixture_files(env):
    """Load the NFS-e Nacional demo data as test fixtures.

    Odoo 19 installs no demo data by default, so the tests load the demo
    companies and the fiscal data they rely on, then the demo NFS-e
    documents of this module. Loading twice is harmless: the documents are
    looked up first and the fixture files are loaded with ``noupdate``.
    """
    if not env.ref("l10n_br_nfse_nacional.demo_nfse_lc", raise_if_not_found=False):
        load_fiscal_fixture_files(env)
        load_fixture_files(
            env,
            "l10n_br_nfse_nacional",
            file_names=["fiscal_document_demo.xml"],
        )
    _ensure_fake_certificates(env)


def _ensure_fake_certificates(env):
    """Give the demo companies the fake A1 certificate that the
    l10n_br_fiscal_certificate post_init_hook only creates with demo data."""
    for company_xmlid in (
        "l10n_br_base.empresa_simples_nacional",
        "l10n_br_base.empresa_lucro_presumido",
    ):
        company = env.ref(company_xmlid, raise_if_not_found=False)
        if not company or company.certificate_id:
            continue
        company.certificate_id = env["certificate.certificate"].create(
            {
                "scope": "l10n_br",
                "pkcs12_password": "123456",
                "content": BinaryBytes(
                    base64.b64decode(
                        misc.create_fake_certificate_file(
                            True,
                            "123456",
                            "EMISSOR A TESTE",
                            "BR",
                            "CERTIFICADO VALIDO TESTE",
                        )
                    )
                ),
                "company_id": company.id,
            }
        )
