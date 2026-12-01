# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The payload must keep matching the XML that was signed and transmitted."""

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged

from .common import unused_cnpj


@tagged("post_install", "-at_install")
class TestPayloadLock(TransactionCase):
    def _event(self, code="2200"):
        model = self.env[f"l10n_br_esocial.event.{code}"]
        return model.create({"company_id": self.env.company.id})

    def test_a_draft_payload_can_change(self):
        event = self._event()
        event.esocial2200_nmTrab = "Rascunho"
        self.assertEqual(event.esocial2200_nmTrab, "Rascunho")

    def test_a_signed_payload_is_frozen(self):
        event = self._event()
        event.write({"esocial_state": "signed"})
        with self.assertRaises(UserError):
            event.esocial2200_nmTrab = "Outro nome"
        # the workflow fields keep working: that is how the return lands
        event.write({"esocial_state": "rejected", "esocial_last_error": "R001"})
        event.esocial2200_nmTrab = "Corrigido depois da rejeição"
        self.assertEqual(event.esocial2200_nmTrab, "Corrigido depois da rejeição")

    def test_a_signed_event_is_not_signed_again(self):
        event = self._event()
        event.write({"esocial_state": "signed"})
        with self.assertRaises(UserError):
            event.action_esocial_generate()

    def test_the_employer_inscription_is_the_cnpj_root(self):
        company = self.env.company
        company.write({"vat": unused_cnpj(self.env)})
        event = self._event("1000")
        self.assertEqual(
            event._esocial_employer_inscription(),
            "".join(c for c in company.vat if c.isdigit())[:8],
        )

    def test_the_full_cnpj_natures_keep_the_whole_inscription(self):
        company_field = self.env["res.company"]._fields.get("legal_nature_id")
        if not company_field:
            self.skipTest("the legal nature field is not installed")
        nature = self.env[company_field.comodel_name].search(
            [("code", "in", ["1015", "101-5"])], limit=1
        )
        if not nature:
            self.skipTest("the legal nature data is not loaded")
        company = self.env.company
        company.write({"vat": unused_cnpj(self.env), "legal_nature_id": nature.id})
        event = self._event("1000")
        self.assertEqual(
            event._esocial_employer_inscription(),
            "".join(c for c in company.vat if c.isdigit()),
        )
