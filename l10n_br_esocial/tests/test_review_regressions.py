# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Regression tests for the defects found by the external review.

Each test here fails on the code as it was reviewed and passes now, so the
review findings cannot silently come back:
* the nested schema models must be reachable by a real user (ACL);
* the lote envelope must carry a well-formed ``nrInsc`` (``BR12.345.678/0001-99``
  is what l10n_br_base stores, and the XSD rejects it);
* a lote can only be transmitted once;
* XML -> Odoo import must handle ``xs:date`` and int-valued selections.
"""

import base64
import datetime
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives.serialization import BestAvailableEncryption, pkcs12
from cryptography.x509.oid import NameOID

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

# The fixtures travel with the module: the CI checkout has no esociallib repo.
SAMPLES = Path(__file__).parent / "data"


@tagged("post_install", "-at_install")
class TestReviewRegressions(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "review")])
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
        cls.pfx = pkcs12.serialize_key_and_certificates(
            name=b"review",
            key=key,
            cert=cert,
            cas=None,
            encryption_algorithm=BestAvailableEncryption(b"secret"),
        )
        cls.cert_pem = cert.public_bytes(serialization.Encoding.PEM)
        cls.key_pem = key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        cls.env.company.write(
            {
                "esocial_pfx": base64.b64encode(cls.pfx),
                "esocial_pfx_password": "secret",
            }
        )

    # ------------------------------------------------------------- ACL

    def test_nested_models_are_reachable_by_a_real_user(self):
        """They were superuser-only: every inline form raised AccessError."""
        admin = self.env.ref("base.user_admin")
        user_env = self.env(user=admin)
        for model in (
            "esocial.2200.dependente",
            "esocial.1200.dmdev",
            "esocial.2299.sucessaovinc",
        ):
            model_id = self.env["ir.model"]._get(model)
            self.assertTrue(
                self.env["ir.model.access"].search_count(
                    [("model_id", "=", model_id.id)]
                ),
                f"no ACL row on {model}",
            )
            user_env[model].check_access("read")

    # ----------------------------------------------------------- lote

    def _signed_lote(self, vat):
        import esociallib

        company = self.env.company
        company.write({"vat": vat, "esocial_tp_insc": "1"})
        source = (SAMPLES / "s1000_evtInfoEmpregador.xml").read_bytes()
        signed = esociallib.sign(
            esociallib.render(esociallib.parse(source)), self.cert_pem, self.key_pem
        )
        event = self.env["l10n_br_esocial.event.1000"].create(
            {
                "esocial_state": "signed",
                "esocial_xml": base64.b64encode(signed),
                "esocial_xml_filename": "t.xml",
            }
        )
        lote = self.env["l10n_br_esocial.lote"].create(
            {
                "grupo": "1",
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "model": "l10n_br_esocial.event.1000",
                            "res_id": event.id,
                            "event_code": "S-1000",
                        },
                    )
                ],
            }
        )
        return lote, event

    def test_lote_nr_insc_is_stripped_to_digits(self):
        from esociallib.comunicacao import validate_lote

        # "BR..." is what base_vat stores; the XSD wants the bare digits
        lote, _event = self._signed_lote("BR12345678000195")
        payload = lote._build_xml()
        self.assertIn(b"12345678000195", payload)
        self.assertEqual(validate_lote(payload), [])

    def test_a_lote_cannot_be_transmitted_twice(self):
        lote, _event = self._signed_lote("12345678000199")
        lote._set_state("sent")
        with self.assertRaises(UserError):
            lote.action_transmit()

    def test_an_already_batched_event_is_not_batched_again(self):
        lote, event = self._signed_lote("12345678000199")
        with self.assertRaises(UserError):  # nothing left to add
            self.env["l10n_br_esocial.lote"].create({}).action_add_events()

    # --------------------------------------------------------- import

    def test_xml_import_handles_dates_and_selections(self):
        import esociallib

        for code, sample in (
            ("1000", "s1000_evtInfoEmpregador.xml"),  # xs:date inside dadosIsencao
            ("2200", "s2200_evtAdmissao.xml"),
        ):
            binding = esociallib.parse((SAMPLES / sample).read_bytes())
            event = self.env[f"l10n_br_esocial.event.{code}"].build_from_binding(
                "esocial", code, binding
            )
            self.assertTrue(event.id, code)


@tagged("post_install", "-at_install")
class TestDeepExport(TransactionCase):
    """The Odoo -> binding export must survive populated nested groups.

    It used to die with ``NoneType has no attribute 'startswith'`` on the first
    nested group that had a record (import_module(None)): the mapping property
    is declared on the concrete event, and the abstract child models do not have
    it. spec_mixin/spec_export now carry it in the context.
    """

    def test_export_does_not_crash_on_deeply_nested_events(self):
        import esociallib

        for code, sample in (
            ("1200", "s1200_evtRemun.xml"),
            ("2200", "s2200_evtAdmissao.xml"),
            ("1000", "s1000_evtInfoEmpregador.xml"),
        ):
            binding = esociallib.parse((SAMPLES / sample).read_bytes())
            event = self.env[f"l10n_br_esocial.event.{code}"].build_from_binding(
                "esocial", code, binding
            )
            exported = event._build_binding(spec_schema="esocial", spec_version=code)
            self.assertTrue(exported, code)


class TestRequiredAndEmployee(TransactionCase):
    """The leiaute decides what is mandatory, and the worker comes from the HR."""

    def test_the_form_marks_the_mandatory_fields_of_the_leiaute(self):
        # the view is created by the install hook, so it has no xmlid
        view = self.env["ir.ui.view"].search(
            [
                ("name", "=", "l10n_br_esocial_event_1200.form.default.spec.auto"),
                ("model", "=", "l10n_br_esocial.event.1200"),
            ],
            limit=1,
        )
        if not view:
            self.skipTest("generated form not created in this database")
        arch = view.arch
        # cpfTrab and perApur are xsd:required in evtRemun
        self.assertIn('name="esocial1200_cpfTrab" required="1"', arch)
        self.assertIn('name="esocial1200_perApur" required="1"', arch)

    def test_the_mandatory_fields_are_named_when_signing(self):
        event = self.env["l10n_br_esocial.event.2200"].create(
            {"company_id": self.env.company.id}
        )
        missing = event._esocial_missing_required()
        self.assertTrue(missing, "an empty S-2200 must report its mandatory fields")
        with self.assertRaises(UserError):
            event.action_esocial_generate()

    def test_the_employee_prefills_the_worker_identification(self):
        employee = self.env["hr.employee"].create(
            {"name": "Prefill Employee", "vat": "52998224725", "birthday": "1990-05-04"}
        )
        event = self.env["l10n_br_esocial.event.2200"].create(
            {"company_id": self.env.company.id, "employee_id": employee.id}
        )
        event._onchange_employee_id()
        self.assertEqual(event.esocial2200_cpfTrab, employee.vat)
        self.assertEqual(event.esocial2200_nmTrab, employee.name)
        self.assertEqual(event.esocial2200_dtNascto, employee.birthday)

    def test_the_employee_does_not_overwrite_a_filled_field(self):
        employee = self.env["hr.employee"].create(
            {"name": "Other Employee", "vat": "52998224725"}
        )
        event = self.env["l10n_br_esocial.event.2200"].create(
            {
                "company_id": self.env.company.id,
                "employee_id": employee.id,
                "esocial2200_cpfTrab": "11144477735",
            }
        )
        event._onchange_employee_id()
        self.assertEqual(event.esocial2200_cpfTrab, "11144477735")
