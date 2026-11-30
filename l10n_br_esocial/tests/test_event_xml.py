# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
import datetime

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12
from cryptography.x509.oid import NameOID

from odoo.exceptions import UserError
from odoo.tests import TransactionCase


class TestEventXml(TransactionCase):
    """Generate + sign the XML from the Odoo record (no hand-written mapper)."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name(
            [
                x509.NameAttribute(NameOID.COUNTRY_NAME, "BR"),
                x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Akretion Test"),
                x509.NameAttribute(NameOID.COMMON_NAME, "akretion test"),
            ]
        )
        now = datetime.datetime.now(datetime.timezone.utc)
        certificate = (
            x509.CertificateBuilder()
            .subject_name(name)
            .issuer_name(name)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .sign(key, hashes.SHA256())
        )
        pfx = pkcs12.serialize_key_and_certificates(
            name=b"test",
            key=key,
            cert=certificate,
            cas=None,
            encryption_algorithm=BestAvailableEncryption(b"secret"),
        )
        company = cls.env.company
        company.write(
            {
                "esocial_pfx": base64.b64encode(pfx),
                "esocial_pfx_password": "secret",
            }
        )
        cls.event = cls.env["l10n_br_esocial.event.3000"].create(
            {
                "esocial3000_Id": "ID1123456780001992026113012000000001",
                "esocial3000_tpAmb": "2",
                "esocial3000_procEmi": "1",
                "esocial3000_verProc": "1.0",
                "esocial3000_tpInsc": "1",
                "esocial3000_nrInsc": "12345678000199",
                "esocial3000_tpEvento": "S-1200",
                "esocial3000_nrRecEvt": "1.1." + "0" * 19,
            }
        )

    def test_generate_signs_a_valid_document(self):
        self.env["l10n_br_esocial.event.3000"].browse(
            self.event.id
        ).action_esocial_generate()
        self.assertEqual(self.event.esocial_state, "signed")
        self.assertTrue(self.event.esocial_xml)
        self.assertEqual(self.event.esocial_xml_filename, f"3000_{self.event.id}.xml")

        xml = base64.b64decode(self.event.esocial_xml)
        self.assertIn(b"<tpEvento>S-1200</tpEvento>", xml)
        self.assertIn(b"xmldsig", xml) if b"xmldsig" in xml else self.assertIn(
            b"Signature", xml
        )

        import esociallib

        self.assertEqual(esociallib.validate(xml), [])

    def test_download_returns_the_stored_file(self):
        with self.assertRaises(UserError):
            self.event.action_esocial_download()
        self.env["l10n_br_esocial.event.3000"].browse(
            self.event.id
        ).action_esocial_generate()
        action = self.event.action_esocial_download()
        self.assertEqual(action["type"], "ir.actions.act_url")
        self.assertIn(
            f"/web/content/l10n_br_esocial.event.3000/{self.event.id}", action["url"]
        )

    def test_missing_certificate_is_reported(self):
        self.env.company.esocial_pfx = False
        with self.assertRaises(UserError):
            self.event.action_esocial_generate()
