# Copyright (C) 2013  Renato Lima - Akretion
# Copyright (C) 2020  Luis Felipe Mileo - KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import base64
import re
import warnings

# See hooks.py: signxml DeprecationWarning must not reach the CI log.
with warnings.catch_warnings():
    warnings.filterwarnings("ignore", category=DeprecationWarning)
    from erpbrasil.assinatura import certificado as cert
    from erpbrasil.assinatura.excecoes import CertificadoExpirado

from odoo import api, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.misc import format_date


class ResCompany(models.Model):
    _inherit = "res.company"

    certificate_id = fields.Many2one(
        comodel_name="certificate.certificate",
        domain="[('company_id', '=', id), ('scope', '=', 'l10n_br')]",
        help="Certificate used to sign and transmit the fiscal documents.",
    )

    certificate = fields.Many2one(
        comodel_name="certificate.certificate",
        string="Certificate in Use",
        compute="_compute_certificate",
        compute_sudo=True,
        recursive=True,
        help="Certificate of the company or, for a branch without certificate, "
        "the one of its closest parent company.",
    )

    @api.depends("certificate_id", "parent_id.certificate")
    def _compute_certificate(self):
        for record in self:
            # A branch can sign with the certificate of its head office: the
            # tax authorities accept a certificate with the same CNPJ root.
            record.certificate = record.certificate_id or record.parent_id.certificate

    def _get_br_certificate(self, only_ecnpj=False):
        """Return the certificate to sign and transmit the fiscal documents of
        the company, as superuser: the users don't need to read it."""
        self.ensure_one()
        certificate = self.sudo().certificate
        if not certificate:
            raise ValidationError(
                self.env._("No certificate set for the company %s.", self.display_name)
            )
        if not certificate.is_valid:
            raise ValidationError(
                self.env._(
                    "The certificate of the company %(company)s is not valid "
                    "(validity: %(start)s to %(end)s).",
                    company=self.display_name,
                    start=format_date(self.env, certificate.date_start),
                    end=format_date(self.env, certificate.date_end),
                )
            )
        if (
            only_ecnpj
            and len(re.sub(r"\D", "", certificate.owner_cnpj_cpf or "")) != 14
        ):
            raise ValidationError(
                self.env._("Only an e-CNPJ certificate can be used for this operation.")
            )
        return certificate

    def _get_br_ecertificate(self, only_ecnpj=False):
        certificate = self._get_br_certificate(only_ecnpj=only_ecnpj)
        try:
            return cert.Certificado(
                # ``erpbrasil.assinatura`` wants the PKCS#12 file base64 encoded
                # as ``bytes`` (a ``str`` is kept as is and rejected by
                # ``cryptography``). Odoo 20.0 reads binary fields as
                # ``BinaryValue`` objects instead of the old ``bin_size`` bytes,
                # so encode the content again as the library expects it.
                arquivo=base64.b64encode(certificate.content),
                senha=certificate.pkcs12_password,
            )
        except CertificadoExpirado as error:
            # ``is_valid`` accepts a certificate until the end of its expiration
            # second (X.509 validity is inclusive) and the signing library
            # refuses it as soon as that second starts: a certificate that
            # expires in the current second is reported by the library alone,
            # so report it in the same way as the checks above.
            raise ValidationError(
                self.env._(
                    "The certificate of the company %(company)s has expired "
                    "(validity: %(start)s to %(end)s).",
                    company=self.display_name,
                    start=format_date(self.env, certificate.date_start),
                    end=format_date(self.env, certificate.date_end),
                )
            ) from error
