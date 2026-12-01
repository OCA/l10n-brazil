# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The ownership matrix: who may transmit each family, and when."""

from odoo.exceptions import UserError, ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestDeclarante(TransactionCase):
    def setUp(self):
        super().setUp()
        self.company = self.env.company
        self.bureau = self.env["res.partner"].create({"name": "BPO Folha Ltda"})

    def _signed(self, code="1299", **values):
        model = self.env[f"l10n_br_esocial.event.{code}"]
        event = model.create({"company_id": self.company.id, **values})
        event.write({"esocial_state": "signed"})
        return event

    def _matrix(self, familia, tipo, **values):
        return self.env["l10n_br_esocial.declarante"].create(
            {
                "company_id": self.company.id,
                "familia": familia,
                "tipo": tipo,
                **values,
            }
        )

    def _lote(self):
        return self.env["l10n_br_esocial.lote"].create({"company_id": self.company.id})

    def test_a_family_declared_by_odoo_is_batched(self):
        event = self._signed(esocial1299_perApur="2026-11")
        lote = self._lote()
        lote.action_add_events()
        self.assertEqual(lote.line_ids.res_id, event.id)

    def test_a_family_declared_by_a_third_party_is_refused(self):
        self._matrix(
            "periodicos", "externo", partner_id=self.bureau.id, date_start="2026-01-01"
        )
        self._signed(esocial1299_perApur="2026-11")
        lote = self._lote()
        with self.assertRaises(UserError) as error:
            lote.action_add_events()
        self.assertIn("BPO Folha Ltda", str(error.exception))
        self.assertFalse(lote.line_ids)

    def test_the_matrix_is_read_at_the_competence(self):
        # the bureau took the payroll over in 2026; 2025 stays with the ERP
        self._matrix(
            "periodicos", "externo", partner_id=self.bureau.id, date_start="2026-01-01"
        )
        old = self._signed(esocial1299_perApur="2025-12")
        lote = self._lote()
        lote.action_add_events()
        self.assertEqual(lote.line_ids.res_id, old.id)

        self._signed(esocial1299_perApur="2026-03")
        with self.assertRaises(UserError):
            self._lote().action_add_events()

    def test_another_family_is_not_affected(self):
        self._matrix(
            "periodicos", "externo", partner_id=self.bureau.id, date_start="2026-01-01"
        )
        admission = self._signed("2200", esocial2200_nmTrab="Fulano")
        lote = self._lote()
        lote.action_add_events()
        self.assertEqual(lote.line_ids.res_id, admission.id)

    def test_an_exclusion_follows_the_family_it_excludes(self):
        self._matrix(
            "periodicos", "externo", partner_id=self.bureau.id, date_start="2026-01-01"
        )
        exclusion = self._signed(
            "3000",
            esocial3000_tpEvento="1299",
            esocial3000_nrRecEvt="1.2.0000000000000000001",
            esocial3000_Id="ID1122233300018120261101000000001",
        )
        with self.assertRaises(UserError):
            self._lote().action_add_events()
        self.assertEqual(exclusion._esocial_family(), "periodicos")

    def test_the_periods_of_a_family_do_not_overlap(self):
        self._matrix(
            "sst", "externo", partner_id=self.bureau.id, date_start="2026-01-01"
        )
        with self.assertRaises(ValidationError):
            self._matrix(
                "sst", "interno", date_start="2026-03-01", date_end="2026-06-30"
            )

    def test_a_closed_delegation_leaves_the_family_to_odoo(self):
        self._matrix(
            "periodicos",
            "externo",
            partner_id=self.bureau.id,
            date_start="2025-01-01",
            date_end="2025-12-31",
        )
        self._signed(esocial1299_perApur="2026-11")
        lote = self._lote()
        lote.action_add_events()
        self.assertTrue(lote.line_ids)
