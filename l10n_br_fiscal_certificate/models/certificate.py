# Copyright (C) 2019  Renato Lima - Akretion
# Copyright (C) 2024  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from contextlib import suppress

from cryptography import x509

from odoo import api, fields, models
from odoo.tools.misc import format_date


class Certificate(models.Model):
    _inherit = "certificate.certificate"

    scope = fields.Selection(
        selection_add=[("l10n_br", "Brazilian Fiscal")],
        default=lambda self: self._default_scope(),
    )

    name = fields.Char(
        compute="_compute_name",
        store=True,
    )

    owner_cnpj_cpf = fields.Char(
        string="CNPJ/CPF",
        compute="_compute_owner_cnpj_cpf",
        store=True,
    )

    issuer_name = fields.Char(
        string="Issuer",
        compute="_compute_issuer_name",
        store=True,
    )

    @api.model
    def _default_scope(self):
        # The certificates of a Brazilian company are fiscal certificates,
        # also when they are uploaded from the Settings.
        return "l10n_br" if self.env.company.country_code == "BR" else False

    @api.depends("subject_common_name")
    def _compute_owner_cnpj_cpf(self):
        for certificate in self:
            cnpj_cpf = ""
            subject = certificate.subject_common_name or ""
            if ":" in subject:
                # Brazilian certificates carry the CNPJ/CPF in the subject CN
                # after the last colon, e.g. "NOME DA EMPRESA:12345678000190".
                cnpj_cpf = subject.rsplit(":", 1)[1]
            certificate.owner_cnpj_cpf = cnpj_cpf

    @api.depends("pem_certificate")
    def _compute_issuer_name(self):
        for certificate in self:
            issuer_name = ""
            pem_certificate = certificate.pem_certificate
            if pem_certificate:
                with suppress(ValueError, TypeError):
                    # The binary value is the PEM certificate itself: Odoo 20.0
                    # reads binary fields as BinaryValue objects whose ``content``
                    # is the raw content (base64 is only used on the wire).
                    x509_cert = x509.load_pem_x509_certificate(pem_certificate.content)
                    issuer_name = self._get_common_name(x509_cert, issuer=True) or ""
            certificate.issuer_name = issuer_name

    @api.depends("subject_common_name", "date_end")
    def _compute_name(self):
        for certificate in self:
            parts = []
            if certificate.subject_common_name:
                parts.append(certificate.subject_common_name)
            if certificate.date_end:
                parts.append(
                    self.env._(
                        "Valid: %s",
                        format_date(self.env, certificate.date_end.date()),
                    )
                )
            certificate.name = " - ".join(parts)
