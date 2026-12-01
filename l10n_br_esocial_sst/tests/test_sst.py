# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The SST family, as a generated module plugged into the hub."""

from odoo.exceptions import UserError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSst(TransactionCase):
    def _cat(self, state=None):
        event = self.env["l10n_br_esocial.event.2210"].create(
            {"company_id": self.env.company.id}
        )
        if state:
            event.write({"esocial_state": state})
        return event

    def test_the_family_is_sst(self):
        self.assertEqual(self._cat()._esocial_family(), "sst")

    def test_a_delegated_sst_family_cannot_be_batched(self):
        provider = self.env["res.partner"].create({"name": "Fornecedor SST"})
        self.env.company.write(
            {
                "esocial_declarante_ids": [
                    (
                        0,
                        0,
                        {
                            "familia": "sst",
                            "tipo": "externo",
                            "partner_id": provider.id,
                            "date_start": "2026-01-01",
                        },
                    )
                ]
            }
        )
        self._cat(state="signed")
        lote = self.env["l10n_br_esocial.lote"].create(
            {"company_id": self.env.company.id}
        )
        with self.assertRaises(UserError):
            lote.action_add_events()
        self.assertFalse(lote.line_ids)
