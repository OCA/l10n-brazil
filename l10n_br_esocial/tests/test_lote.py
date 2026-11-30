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


class TestLote(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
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
        pfx = pkcs12.serialize_key_and_certificates(
            name=b"test",
            key=key,
            cert=cert,
            cas=None,
            encryption_algorithm=BestAvailableEncryption(b"secret"),
        )
        cls.env.company.write(
            {"esocial_pfx": base64.b64encode(pfx), "esocial_pfx_password": "secret"}
        )
        cls.lote = cls.env["l10n_br_esocial.lote"].create({})

    # ------------------------------------------------------- state machine

    def test_transitions_are_guarded(self):
        self.lote._set_state("sent")
        self.assertEqual(self.lote.state, "sent")
        with self.assertRaises(UserError):
            self.lote._set_state("draft")  # not allowed from sent
        self.lote._set_state("done")
        self.assertEqual(self.lote.state, "done")

    def test_error_can_go_back_to_draft(self):
        lote = self.env["l10n_br_esocial.lote"].create({"state": "draft"})
        lote._set_state("sent")
        lote._set_state("error")
        lote.action_reset_draft()
        self.assertEqual(lote.state, "draft")
        self.assertFalse(lote.protocolo)

    # --------------------------------------------------------------- lote

    def test_empty_lote_cannot_be_transmitted(self):
        with self.assertRaises(UserError):
            self.lote.action_transmit()

    def test_group_of_an_event_is_derived_from_its_code(self):
        self.assertEqual(self.lote._event_group("l10n_br_esocial.event.1000"), 1)
        self.assertEqual(self.lote._event_group("l10n_br_esocial.event.2200"), 2)
        self.assertEqual(self.lote._event_group("l10n_br_esocial.event.1200"), 3)
        # S-3000 inherits the group of the event it excludes: never guessed
        self.assertIsNone(self.lote._event_group("l10n_br_esocial.event.3000"))

    def test_an_event_without_group_is_refused(self):
        """S-3000 has no group of its own: the lote must not guess it."""
        self.env["l10n_br_esocial.event.3000"].create(
            {
                "esocial3000_Id": "ID1123456780001992026113012000000001",
                "esocial3000_tpAmb": "2",
                "esocial3000_procEmi": "1",
                "esocial3000_verProc": "1.0",
                "esocial3000_tpInsc": "1",
                "esocial3000_nrInsc": "12345678000199",
                "esocial3000_tpEvento": "S-1200",
                "esocial3000_nrRecEvt": "1.1." + "0" * 19,
                "esocial_state": "signed",
            }
        )
        with self.assertRaises(UserError):
            self.lote.action_add_events()

    def test_transmit_requires_a_certificate(self):
        self.lote.write(
            {
                "grupo": "1",
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "model": "l10n_br_esocial.event.1000",
                            "res_id": 1,
                            "event_code": "S-1000",
                        },
                    )
                ],
            }
        )
        self.env.company.esocial_pfx = False
        with self.assertRaises(UserError):
            self.lote.action_transmit()
