# Copyright 2019 Akretion - Renato Lima <renato.lima@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
from datetime import datetime, timedelta, timezone

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID, ObjectIdentifier
from erpbrasil.assinatura import misc
from lxml import etree

from odoo import Command, fields
from odoo.exceptions import AccessError, ValidationError
from odoo.tests import TransactionCase, new_test_user, tagged


@tagged("post_install", "-at_install")
class TestCertificate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company_model = cls.env["res.company"]
        cls.certificate_model = cls.env["certificate.certificate"]
        cls.company = cls._create_compay()
        cls._switch_user_company(cls.env.user, cls.company)

        cls.cert_country = "BR"
        cls.cert_issuer_a = "EMISSOR A TESTE"
        cls.cert_issuer_b = "EMISSOR B TESTE"
        cls.cert_subject_valid = "CERTIFICADO VALIDO TESTE"
        cls.cert_date_exp = fields.Datetime.today() + timedelta(days=365)
        cls.cert_subject_invalid = "CERTIFICADO INVALIDO TESTE"
        cls.cert_passwd = "123456"

        cls.certificate_valid = misc.create_fake_certificate_file(
            valid=True,
            passwd=cls.cert_passwd,
            issuer=cls.cert_issuer_a,
            country=cls.cert_country,
            subject=cls.cert_subject_valid,
        )
        cls.certificate_invalid = misc.create_fake_certificate_file(
            valid=False,
            passwd=cls.cert_passwd,
            issuer=cls.cert_issuer_b,
            country=cls.cert_country,
            subject=cls.cert_subject_invalid,
        )

    @classmethod
    def _create_compay(cls):
        """Creating a company"""
        company = cls.env["res.company"].create(
            {
                "name": "Company Test Fiscal BR",
                "vat": "42.245.642/0001-09",
                "country_id": cls.env.ref("base.br").id,
                "state_id": cls.env.ref("base.state_br_sp").id,
            }
        )
        return company

    @classmethod
    def _switch_user_company(cls, user, company):
        """Add a company to the user's allowed & set to current."""
        user.write(
            {
                "company_ids": [Command.set((company + user.company_ids).ids)],
                "company_id": company.id,
            }
        )

    def _certificate_vals(self, cert_file, passwd=None, company=None):
        return {
            "scope": "l10n_br",
            "pkcs12_password": passwd or self.cert_passwd,
            "content": cert_file,
            "company_id": (company or self.company).id,
        }

    @staticmethod
    def _other_name_value(text):
        """DER encode an otherName payload the way the Brazilian PKI does"""
        payload = text.encode("ascii")
        return b"\x04" + bytes([len(payload)]) + payload

    def _certificate_with_other_names(
        self, subject, other_names=(), serial_number=None
    ):
        """Create a certificate carrying ICP-Brasil otherNames

        The certificates the Brazilian PKI issues to a company don't always
        carry the CNPJ in the common name: the subject has the company name in
        the CN, the numeric organizational unit of the registration authority
        and the tax id in the subject alternative name.
        """
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        attributes = [
            x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
            x509.NameAttribute(NameOID.ORGANIZATION_NAME, "ICP-Brasil"),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "AC VALID BRASIL"),
            x509.NameAttribute(NameOID.ORGANIZATIONAL_UNIT_NAME, "62226170000146"),
        ]
        if serial_number:
            attributes.append(x509.NameAttribute(NameOID.SERIAL_NUMBER, serial_number))
        attributes.append(x509.NameAttribute(NameOID.COMMON_NAME, subject))
        name = x509.Name(attributes)
        builder = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(datetime.now(timezone.utc) - timedelta(days=1))
            .not_valid_after(datetime.now(timezone.utc) + timedelta(days=365))
        )
        if other_names:
            builder = builder.add_extension(
                x509.SubjectAlternativeName(
                    [
                        x509.OtherName(ObjectIdentifier(oid), value)
                        for oid, value in other_names
                    ]
                ),
                critical=False,
            )
        certificate = builder.sign(key, hashes.SHA256())
        return self.certificate_model.create(
            {
                "scope": "l10n_br",
                "company_id": self.company.id,
                # core expects the content base64 encoded, as the p12 fixtures
                "content": base64.b64encode(
                    certificate.public_bytes(serialization.Encoding.PEM)
                ),
            }
        )

    def test_valid_certificate(self):
        """Create and check a valid certificate"""
        cert = self.certificate_model.create(
            self._certificate_vals(self.certificate_valid)
        )

        self.assertEqual(cert.issuer_name, self.cert_issuer_a)
        self.assertEqual(cert.subject_common_name, self.cert_subject_valid)
        self.assertEqual(cert.date_end.year, self.cert_date_exp.year)
        self.assertEqual(cert.date_end.month, self.cert_date_exp.month)
        self.assertEqual(cert.date_end.day, self.cert_date_exp.day)
        self.assertEqual(cert.is_valid, True)
        self.assertEqual(cert.owner_cnpj_cpf, "")
        self.assertTrue(cert.name.startswith("CERTIFICADO VALIDO TESTE - Valid:"))

    def test_default_scope(self):
        """The certificates of a Brazilian company are fiscal certificates"""
        vals = self._certificate_vals(self.certificate_valid)
        del vals["scope"]
        cert = self.certificate_model.create(vals)
        self.assertEqual(cert.scope, "l10n_br")

        other_company = self.company_model.create(
            {"name": "Company Test US", "country_id": self.env.ref("base.us").id}
        )
        vals["company_id"] = other_company.id
        cert = self.certificate_model.with_company(other_company).create(vals)
        self.assertFalse(cert.scope)

    def test_certificate_wrong_password(self):
        """Write a valid certificate with wrong password"""
        with self.assertRaises(ValidationError):
            self.certificate_model.create(
                self._certificate_vals(self.certificate_valid, passwd="INVALID")
            )

    def test_invalid_certificate(self):
        """Create and check an expired certificate is flagged as invalid"""
        cert = self.certificate_model.create(
            self._certificate_vals(self.certificate_invalid)
        )
        self.assertFalse(cert.is_valid)

    def test_company_certificate(self):
        """The certificate set in the company is used"""
        company = self.env.company
        self.assertFalse(company.certificate)
        with self.assertRaises(ValidationError):
            company._get_br_ecertificate()

        cert = self.certificate_model.create(
            self._certificate_vals(self.certificate_valid)
        )
        company.certificate_id = cert
        self.assertEqual(company.certificate, cert)
        self.assertEqual(company._get_br_certificate(), cert)
        self.assertTrue(company._get_br_ecertificate())

    def test_company_certificate_expired(self):
        """An expired certificate can't be used"""
        company = self.env.company
        company.certificate_id = self.certificate_model.create(
            self._certificate_vals(self.certificate_invalid)
        )
        with self.assertRaises(ValidationError):
            company._get_br_ecertificate()

    def test_branch_uses_parent_certificate(self):
        """A branch without certificate uses the one of its parent company"""
        parent_cert = self.certificate_model.create(
            self._certificate_vals(self.certificate_valid)
        )
        self.company.certificate_id = parent_cert
        branch = self.company_model.create(
            {"name": "Branch Test Fiscal BR", "parent_id": self.company.id}
        )
        self.assertEqual(branch.certificate, parent_cert)
        self.assertTrue(branch._get_br_ecertificate())

        branch_cert = self.certificate_model.create(
            self._certificate_vals(self.certificate_valid, company=branch)
        )
        branch.certificate_id = branch_cert
        self.assertEqual(branch.certificate, branch_cert)
        # The parent company doesn't use the certificate of its branch
        self.assertEqual(self.company.certificate, parent_cert)

    def test_only_ecnpj(self):
        """Only a certificate issued to a CNPJ is used when only_ecnpj is set"""
        company = self.env.company
        company.certificate_id = self.certificate_model.create(
            self._certificate_vals(self.certificate_valid)
        )
        self.assertTrue(company._get_br_ecertificate())
        with self.assertRaises(ValidationError):
            company._get_br_ecertificate(only_ecnpj=True)

        company.certificate_id = self.certificate_model.create(
            self._certificate_vals(
                misc.create_fake_certificate_file(
                    valid=True,
                    passwd=self.cert_passwd,
                    issuer=self.cert_issuer_a,
                    country=self.cert_country,
                    subject="COMPANY TEST FISCAL BR:42245642000109",
                )
            )
        )
        self.assertEqual(company.certificate.owner_cnpj_cpf, "42245642000109")
        self.assertTrue(company._get_br_ecertificate(only_ecnpj=True))

    def test_owner_cnpj_cpf_from_other_name(self):
        """An e-CNPJ keeps its CNPJ outside of the common name"""
        certificate = self._certificate_with_other_names(
            "COMPANY TEST FISCAL BR",
            [
                ("2.16.76.1.3.2", self._other_name_value("RESPONSIBLE TEST")),
                ("2.16.76.1.3.3", self._other_name_value("42245642000109")),
            ],
        )
        self.assertEqual(certificate.subject_common_name, "COMPANY TEST FISCAL BR")
        self.assertEqual(certificate.owner_cnpj_cpf, "42245642000109")
        self.company.certificate_id = certificate
        self.assertEqual(self.company._get_br_certificate(only_ecnpj=True), certificate)

    def test_owner_cpf_from_other_name(self):
        """The CPF follows the birth date in the alternative name of an e-CPF"""
        certificate = self._certificate_with_other_names(
            "PERSON TEST",
            [
                (
                    "2.16.76.1.3.1",
                    self._other_name_value(
                        # DOC-ICP-04: birth date, CPF, NIS, RG, issuing body
                        "010119801234567890100000000000000000123456789SSPSP "
                    ),
                )
            ],
        )
        self.assertEqual(certificate.owner_cnpj_cpf, "12345678901")
        self.company.certificate_id = certificate
        with self.assertRaises(ValidationError):
            self.company._get_br_certificate(only_ecnpj=True)

    def test_owner_cpf_from_other_name_and_common_name(self):
        """The full e-CPF alternative name doesn't shift the CPF of the CN"""
        certificate = self._certificate_with_other_names(
            "PERSON TEST:12345678901",
            [
                (
                    "2.16.76.1.3.1",
                    self._other_name_value(
                        "010119801234567890100000000000000000123456789SSPSP "
                    ),
                )
            ],
        )
        self.assertEqual(certificate.owner_cnpj_cpf, "12345678901")

    def test_owner_cnpj_cpf_from_serial_number(self):
        """The holder CNPJ may come as the serialNumber of the subject"""
        certificate = self._certificate_with_other_names(
            "COMPANY TEST FISCAL BR", serial_number="42245642000109"
        )
        self.assertEqual(certificate.owner_cnpj_cpf, "42245642000109")
        self.company.certificate_id = certificate
        self.assertEqual(self.company._get_br_certificate(only_ecnpj=True), certificate)

    def test_owner_cnpj_cpf_ignores_authority_cnpj(self):
        """The CNPJ of the registration authority is not the holder tax id"""
        certificate = self._certificate_with_other_names("COMPANY TEST FISCAL BR")
        self.assertEqual(certificate.owner_cnpj_cpf, "")

    def test_fiscal_user_cannot_read_certificate(self):
        """A fiscal user can't read the certificate, but can still sign with it"""
        cert = self.certificate_model.create(
            self._certificate_vals(self.certificate_valid)
        )
        self.company.certificate_id = cert
        user = new_test_user(
            self.env,
            login="fiscal_user_test",
            groups="base.group_user,l10n_br_fiscal.group_user",
            company_id=self.company.id,
            company_ids=[Command.set(self.company.ids)],
        )
        with self.assertRaises(AccessError):
            cert.with_user(user).read(["content", "pkcs12_password"])
        with self.assertRaises(AccessError):
            self.env["certificate.key"].with_user(user).search([])

        company = self.company.with_user(user)
        self.assertEqual(company._get_br_certificate(), cert)
        self.assertTrue(company._get_br_ecertificate())

        # The certificates page of the company form is hidden from the user
        arch = etree.fromstring(
            company.get_view(self.env.ref("base.view_company_form").id)["arch"]
        )
        self.assertFalse(arch.xpath("//page[@name='certificate']"))
        self.assertFalse(arch.xpath("//field[@name='certificate_id']"))
