# Copyright (C) 2019  Renato Lima - Akretion
# Copyright (C) 2024  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import base64
import re
from contextlib import suppress

from cryptography import x509

from odoo import _, api, fields, models
from odoo.tools.misc import format_date

# The Brazilian PKI doesn't require the tax id of the certificate holder in the
# common name: an e-CNPJ may carry only the company name there and keep the CNPJ
# in the subject alternative name, where 2.16.76.1.3.3 holds the CNPJ and
# 2.16.76.1.3.1 the birth date, CPF, NIS, RG and UF of an e-CPF. The numeric
# organizational units of the subject hold the CNPJ of the certificate
# authority, never the one of the holder.
OTHER_NAME_CNPJ = "2.16.76.1.3.3"
OTHER_NAME_CPF = "2.16.76.1.3.1"
CPF_BIRTH_DATE_LENGTH = 8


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

    @api.depends("subject_common_name", "pem_certificate")
    def _compute_owner_cnpj_cpf(self):
        for certificate in self:
            certificate.owner_cnpj_cpf = certificate._get_owner_cnpj_cpf()

    def _get_owner_cnpj_cpf(self):
        """Return the CNPJ/CPF of the certificate holder."""
        self.ensure_one()
        cnpj_cpf = self._get_owner_cnpj_cpf_from_other_name()
        if cnpj_cpf:
            return cnpj_cpf
        # Certificates issued to a person carry the tax id after a colon of the
        # common name, e.g. "NOME DA EMPRESA:12345678000190".
        subject = self.subject_common_name or ""
        if ":" not in subject:
            return ""
        cnpj_cpf = re.sub(r"\D", "", subject.rsplit(":", 1)[1])
        return cnpj_cpf if len(cnpj_cpf) in (11, 14) else ""

    def _get_owner_cnpj_cpf_from_other_name(self):
        """Return the CNPJ/CPF stored in the subject alternative name."""
        self.ensure_one()
        pem_certificate = self.with_context(bin_size=False).pem_certificate
        if not pem_certificate:
            return ""
        with suppress(ValueError, TypeError, x509.ExtensionNotFound):
            x509_cert = x509.load_pem_x509_certificate(
                base64.b64decode(pem_certificate)
            )
            alternative_names = x509_cert.extensions.get_extension_for_class(
                x509.SubjectAlternativeName
            ).value
            for name in alternative_names:
                if not isinstance(name, x509.OtherName):
                    continue
                # The value is DER encoded: an OCTET STRING wrapping the text.
                text = re.sub(rb"[^\x20-\x7e]", b"", name.value).decode("ascii")
                if name.type_id.dotted_string == OTHER_NAME_CNPJ:
                    match = re.search(r"\d{14}", text)
                    return match.group(0) if match else ""
                if name.type_id.dotted_string == OTHER_NAME_CPF:
                    # The CPF follows the 8 digits of the birth date.
                    match = re.search(r"\d{11}", text[CPF_BIRTH_DATE_LENGTH:])
                    return match.group(0) if match else ""
        return ""

    @api.depends("pem_certificate")
    def _compute_issuer_name(self):
        for certificate in self:
            issuer_name = ""
            pem_certificate = certificate.with_context(bin_size=False).pem_certificate
            if pem_certificate:
                with suppress(ValueError, TypeError):
                    x509_cert = x509.load_pem_x509_certificate(
                        base64.b64decode(pem_certificate)
                    )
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
                    _(
                        "Valid: %s",
                        format_date(self.env, certificate.date_end.date()),
                    )
                )
            certificate.name = " - ".join(parts)
