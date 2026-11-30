# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The thin remuneration layer: declarer mode, end to end.

It must hold what a payroll produces (rubric + quantity + value, no computation),
turn it into a real S-1200 which the official XSD accepts once signed, and stay
compatible with the `payroll` bridge (same vocabulary as hr.payslip.line).
"""

import base64
import datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import (
    BestAvailableEncryption,
    pkcs12,
)
from cryptography.x509.oid import NameOID

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestRemuneracao(TransactionCase):
    @classmethod
    def _unused_cpf(cls, seed=10_000_000):
        """A valid CPF that no partner owns yet.

        The demo data ships partners with the usual test CPFs, and l10n_br_base
        refuses a duplicate: hard coding one makes the class fail on any database
        that loaded the demo data.
        """

        def check_digit(digits):
            total = sum(
                int(digit) * weight
                for digit, weight in zip(
                    digits, range(len(digits) + 1, 1, -1), strict=False
                )
            )
            rest = (total * 10) % 11
            return 0 if rest == 10 else rest

        while True:
            base = f"{seed:09d}"
            cpf = base + str(check_digit(base))
            cpf += str(check_digit(cpf))
            seed += 1
            if not cls.env["res.partner"].search_count([("vat", "=", cpf)], limit=1):
                return cpf

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "remun")])
        now = datetime.datetime.now(datetime.timezone.utc)
        cert = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(1)
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .sign(key, hashes.SHA256())
        )
        cls.env.company.write(
            {
                "vat": "12345678000195",
                "esocial_tp_insc": "1",
                "esocial_pfx": base64.b64encode(
                    pkcs12.serialize_key_and_certificates(
                        name=b"remun",
                        key=key,
                        cert=cert,
                        cas=None,
                        encryption_algorithm=BestAvailableEncryption(b"secret"),
                    )
                ),
                "esocial_pfx_password": "secret",
            }
        )
        cls.employee = cls.env["hr.employee"].create(
            {"name": "Review Employee", "vat": cls._unused_cpf()}
        )
        cls.rubrica = cls.env["l10n_br_esocial.rubrica"].create(
            {
                "code": "0010",
                "name": "Salário base",
                "ide_tab_rubr": "1",
                "nat_rubr": "1000",
                "tp_rubr": "1",
            }
        )
        cls.remuneracao = cls.env["l10n_br_esocial.remuneracao"].create(
            {
                "employee_id": cls.employee.id,
                "date_from": "2026-03-01",
                "date_to": "2026-03-31",
                "nr_insc": "12345678000195",
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "rubrica_id": cls.rubrica.id,
                            "code": "0010",
                            "quantity": 1.0,
                            "amount": 5000.0,
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "rubrica_id": cls.rubrica.id,
                            "code": "0500",
                            "quantity": 1.0,
                            "amount": 250.0,
                        },
                    ),
                ],
            }
        )

    def test_competencia_and_total(self):
        self.assertEqual(self.remuneracao.per_apur, "2026-03")
        self.assertEqual(self.remuneracao.total_amount, 5250.0)
        self.assertEqual(len(self.remuneracao.line_ids), 2)
        # payroll-compatible vocabulary, so the bridge is a link not a rewrite
        for name in ("quantity", "rate", "amount"):
            self.assertIn(name, self.env["l10n_br_esocial.remuneracao.line"]._fields)

    def test_build_s1200_from_the_competence(self):
        """Declarer mode: the record becomes a real, valid S-1200."""
        import esociallib

        self.remuneracao.action_build_s1200()
        self.assertTrue(self.remuneracao.event_id)
        self.assertEqual(self.remuneracao.state, "declared")

        event = self.remuneracao.event_id
        self.assertTrue(event.esocial_xml, "the signed XML is produced on declare")
        signed = base64.b64decode(event.esocial_xml)
        # the strongest available proof: the official XSD, with the signature
        self.assertEqual(esociallib.validate(signed), [])
        self.assertIn(b"<codRubr>0010</codRubr>", signed)
        self.assertIn(b"<vrRubr>5000.00</vrRubr>", signed)
        self.assertIn(b"<perApur>2026-03</perApur>", signed)
        self.assertNotIn(b"xsi:type", signed)

    def test_a_competence_cannot_be_declared_twice(self):
        self.remuneracao.action_build_s1200()
        with self.assertRaises(ValueError):
            self.remuneracao.action_build_s1200()
