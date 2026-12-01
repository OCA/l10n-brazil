# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The generated events of the periodicos family."""

from odoo.tests import TransactionCase, tagged

CODES = ("1202", "1207", "1260", "1270", "1280")


@tagged("post_install", "-at_install")
class TestFamily(TransactionCase):
    def test_the_events_are_registered_and_keep_their_family(self):
        for code in CODES:
            event = self.env[f"l10n_br_esocial.event.{code}"].create(
                {"company_id": self.env.company.id}
            )
            self.assertTrue(event._fields, code)
            self.assertEqual(event._esocial_family(), "periodicos", code)
