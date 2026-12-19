# Copyright (C) 2019  Renato Lima - Akretion
# Copyright (C) 2024  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import base64
import re
from contextlib import suppress

from cryptography import x509
from cryptography.x509.oid import NameOID

from odoo import _, api, fields, models
from odoo.tools.misc import format_date

# The Brazilian PKI doesn't require the tax id of the certificate holder in the
# common name: an e-CNPJ may carry only the company name there and keep the CNPJ
# in the subject alternative name, where 2.16.76.1.3.3 holds the CNPJ and
# 2.16.76.1.3.1 the birth date, CPF, NIS, RG and issuing body of an e-CPF. Since
# Resolution CG ICP-Brasil 211/2024 the tax id may also be the serialNumber
# attribute of the subject, which replaces the e-CNPJ A1 certificate. The
# numeric organizational units of the subject hold the CNPJ of the registration
# authority (or values such as "presencial"), never the one of the holder.
OTHER_NAME_CNPJ = "2.16.76.1.3.3"
OTHER_NAME_CPF = "2.16.76.1.3.1"
CPF_BIRTH_DATE_LENGTH = 8
# DER string tags wrapping an otherName value:
# OCTET STRING, UTF8String, PrintableString, IA5String
DER_STRING_TAGS = (0x04, 0x0C, 0x13, 0x16)


def _decode_other_name(value):
    """Return the text of a DER encoded otherName value."""
    if len(value) < 2 or value[0] not in DER_STRING_TAGS or value[1] >= 0x80:
        return ""
    return value[2 : 2 + value[1]].decode("latin-1")


def _only_tax_id(value):
    """Return the digits of a CNPJ/CPF, or an empty string when invalid."""
    tax_id = re.sub(r"\D", "", value or "")
    return tax_id if len(tax_id) in (11, 14) else ""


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
        x509_cert = self._get_x509_certificate()
        if x509_cert:
            cnpj_cpf = self._get_owner_cnpj_cpf_from_other_name(
                x509_cert
            ) or self._get_owner_cnpj_cpf_from_serial_number(x509_cert)
            if cnpj_cpf:
                return cnpj_cpf
        # Older certificates carry the tax id after a colon of the common name,
        # e.g. "NOME DA EMPRESA:12345678000190".
        subject = self.subject_common_name or ""
        if ":" not in subject:
            return ""
        return _only_tax_id(subject.rsplit(":", 1)[1])

    def _get_x509_certificate(self):
        """Return the certificate loaded from the PEM content, if any."""
        self.ensure_one()
        pem_certificate = self.with_context(bin_size=False).pem_certificate
        if not pem_certificate:
            return None
        with suppress(ValueError, TypeError):
            return x509.load_pem_x509_certificate(base64.b64decode(pem_certificate))
        return None

    def _get_owner_cnpj_cpf_from_other_name(self, x509_cert):
        """Return the CNPJ/CPF stored in the subject alternative name."""
        with suppress(x509.ExtensionNotFound):
            alternative_names = x509_cert.extensions.get_extension_for_class(
                x509.SubjectAlternativeName
            ).value
            for name in alternative_names:
                if not isinstance(name, x509.OtherName):
                    continue
                dotted = name.type_id.dotted_string
                if dotted not in (OTHER_NAME_CNPJ, OTHER_NAME_CPF):
                    continue
                text = _decode_other_name(name.value)
                if dotted == OTHER_NAME_CNPJ:
                    cnpj = text[:14]
                    if cnpj.isdigit():
                        return cnpj
                else:
                    # The CPF follows the 8 digits of the birth date.
                    cpf = text[CPF_BIRTH_DATE_LENGTH : CPF_BIRTH_DATE_LENGTH + 11]
                    if cpf.isdigit() and cpf != "0" * 11:
                        return cpf
        return ""

    def _get_owner_cnpj_cpf_from_serial_number(self, x509_cert):
        """Return the CNPJ/CPF stored in the serialNumber attribute."""
        for attribute in x509_cert.subject.get_attributes_for_oid(
            NameOID.SERIAL_NUMBER
        ):
            tax_id = _only_tax_id(attribute.value)
            if tax_id:
                return tax_id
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
