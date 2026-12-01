# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Audit mode: import what the bureau transmitted, and the task-level UI.

The point of the import is to make the received totalizers explainable: the
competence holds the numbers the bureau declared, so S-500x can be compared with
something the employer owns.
"""

import base64
from pathlib import Path

from odoo.exceptions import AccessError
from odoo.tests import TransactionCase, tagged

# The fixtures travel with the module: the CI checkout has no esociallib repo.
SAMPLES = Path(__file__).parent / "data"


@tagged("post_install", "-at_install")
class TestAuditImport(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.employee = cls.env["hr.employee"].create({"name": "Bureau Employee"})
        # the vendor fixture declares a synthetic CPF (12345678901) that fails
        # the CPF check: write it on the partner to mimic a bureau payload
        partner = cls.employee.work_contact_id
        cls.env.cr.execute(
            "UPDATE res_partner SET vat = %s WHERE id = %s",
            ("12345678901", partner.id),
        )
        cls.env.invalidate_all()

    def _import(self, filename="lote_bureau.xml"):
        raw = (SAMPLES / "s1200_evtRemun.xml").read_bytes()
        wizard = self.env["l10n_br_esocial.import.xml"].create(
            {"xml_file": base64.b64encode(raw), "filename": filename}
        )
        wizard.action_import()
        return wizard

    def test_import_creates_the_competence_and_lines(self):
        wizard = self._import()
        self.assertEqual(wizard.event_code, "S-1200")
        remuneracoes = self.env["l10n_br_esocial.remuneracao"].search(
            [("source", "=", "import")]
        )
        self.assertEqual(len(remuneracoes), 1)
        remuneracao = remuneracoes
        self.assertEqual(remuneracao.employee_id, self.employee)
        self.assertEqual(remuneracao.state, "imported")
        self.assertEqual(remuneracao.source_ref, "lote_bureau.xml")
        self.assertTrue(remuneracao.source_xml, "the original payload is kept")
        self.assertTrue(remuneracao.per_apur)
        self.assertTrue(remuneracao.line_ids)
        self.assertNotEqual(remuneracao.total_amount, 0.0)
        # the rubric is mapped onto the catalogue, creating it when unknown
        self.assertTrue(all(remuneracao.line_ids.mapped("rubrica_id")))

    def test_import_is_idempotent(self):
        self._import()
        count = self.env["l10n_br_esocial.remuneracao"].search_count(
            [("source", "=", "import")]
        )
        self._import()
        self.assertEqual(
            self.env["l10n_br_esocial.remuneracao"].search_count(
                [("source", "=", "import")]
            ),
            count,
        )


@tagged("post_install", "-at_install")
class TestTaskUi(TransactionCase):
    """Curated entry points, and the schema forms kept behind the manager."""

    def _groups(self, xmlid):
        menu = self.env.ref(xmlid)
        return menu.group_ids if "group_ids" in menu._fields else menu.groups_id

    def test_layout_forms_are_manager_only(self):
        """The raw leiaute form is the fallback for a task screen, not the entry.

        S-2200 and S-1200 have a task view (Admissões, Remuneração); the layout
        form stays reachable, but for the manager.
        """
        manager = self.env.ref("l10n_br_esocial.group_esocial_manager")
        for xmlid in (
            "l10n_br_esocial.menu_l10n_br_esocial_event_2200",
            "l10n_br_esocial.menu_l10n_br_esocial_event_1200",
        ):
            self.assertIn(manager, self._groups(xmlid), xmlid)

    def test_operational_events_are_open_to_the_operator(self):
        """Exclusão, desligamento, pagamento and fechamento are daily work."""
        manager = self.env.ref("l10n_br_esocial.group_esocial_manager")
        for xmlid in (
            "l10n_br_esocial.menu_l10n_br_esocial_event_3000",
            "l10n_br_esocial.menu_l10n_br_esocial_event_2299",
            "l10n_br_esocial.menu_l10n_br_esocial_event_1210",
            "l10n_br_esocial.menu_l10n_br_esocial_event_1299",
        ):
            self.assertNotIn(manager, self._groups(xmlid), xmlid)

    def test_task_menus_exist(self):
        for xmlid in (
            "l10n_br_esocial.menu_l10n_br_esocial_vinculos",
            "l10n_br_esocial.menu_l10n_br_esocial_folha",
            "l10n_br_esocial.menu_l10n_br_esocial_transmissao",
            "l10n_br_esocial.menu_l10n_br_esocial_configuracao",
            "l10n_br_esocial.menu_l10n_br_esocial_admissao",
            "l10n_br_esocial.menu_l10n_br_esocial_remuneracao",
            "l10n_br_esocial.menu_l10n_br_esocial_pendencias",
            "l10n_br_esocial.menu_l10n_br_esocial_import_xml",
            "l10n_br_esocial.menu_l10n_br_esocial_lote",
        ):
            self.assertTrue(self.env.ref(xmlid), xmlid)

    def test_an_outsider_can_no_longer_open_events(self):
        """The models used to grant 1,1,1,1 to every internal user."""
        outsider = self.env.ref("base.user_demo", raise_if_not_found=False)
        if not outsider or outsider.has_group("l10n_br_esocial.group_esocial_user"):
            self.skipTest("no outsider user in this database")
        with self.assertRaises(AccessError):
            self.env(user=outsider)["l10n_br_esocial.event.1200"].check_access("read")
