# Copyright (C) 2021 - Luis Felipe Mileo - KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import base64
import logging
import warnings

from odoo.tools import BinaryBytes

_logger = logging.getLogger(__name__)

# erpbrasil.assinatura pulls in signxml, which emits a DeprecationWarning at
# import time (OpenSSL.crypto.verify deprecated); OCA CI escalates log
# warnings to errors, so silence it while importing.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    from erpbrasil.assinatura import misc


def post_init_hook(env):
    def prepare_fake_certificate_vals(
        valid=True,
        passwd="123456",
        issuer="EMISSOR A TESTE",
        country="BR",
        subject="CERTIFICADO VALIDO TESTE",
    ):
        return {
            "scope": "l10n_br",
            "pkcs12_password": passwd,
            # ``misc.create_fake_certificate_file`` returns the PKCS#12 file
            # base64 encoded and Odoo 20.0 rejects plain bytes in binary
            # fields: pass the decoded content as a BinaryValue.
            "content": BinaryBytes(
                base64.b64decode(
                    misc.create_fake_certificate_file(
                        valid, passwd, issuer, country, subject
                    )
                )
            ),
        }

    env.cr.execute(
        "select demo from ir_module_module where name='l10n_br_fiscal_certificate';"
    )
    if env.cr.fetchone()[0]:
        companies = [
            env.ref("base.main_company", raise_if_not_found=False),
            env.ref("l10n_br_base.empresa_simples_nacional", raise_if_not_found=False),
            env.ref("l10n_br_base.empresa_lucro_presumido", raise_if_not_found=False),
            env.ref("l10n_br_base.empresa_lucro_real", raise_if_not_found=False),
        ]
        try:
            certificate_model = env["certificate.certificate"]
            for company in companies:
                if not company:
                    continue
                vals = prepare_fake_certificate_vals()
                vals["company_id"] = company.id
                company.certificate_id = certificate_model.create(vals)
        except NameError:  # (means from erpbrasil.assinatura import misc failed)
            _logger.error(
                env._(
                    "Python Library erpbrasil.assinatura not installed!"
                    "You can install it later with: pip install erpbrasil.assinatura."
                    "Demo companies fake A1 certificates were not created."
                )
            )
