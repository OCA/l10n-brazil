# Copyright 2026 Akretion (<http://www.akretion.com>).
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import SUPERUSER_ID, api


def migrate(cr, version):
    """Recompute the holder tax id of the certificates already stored.

    ``owner_cnpj_cpf`` now also reads the subject alternative name, where the
    Brazilian PKI keeps the CNPJ of an e-CNPJ, so the values stored by the
    previous version must be refreshed: a company whose certificate carries the
    CNPJ only there would otherwise stay rejected as "not an e-CNPJ" until
    somebody re-uploads it.
    """
    if not version:
        return
    env = api.Environment(cr, SUPERUSER_ID, {})
    certificates = (
        env["certificate.certificate"].with_context(active_test=False).search([])
    )
    env.add_to_compute(certificates._fields["owner_cnpj_cpf"], certificates)
    env.flush_all()
