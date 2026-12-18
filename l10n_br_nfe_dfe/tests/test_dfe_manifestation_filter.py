# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests import tagged
from odoo.tests.common import TransactionCase

KEY_ACK = "35200159594315000157550010000000012062777161"
KEY_FINAL = "35200159594315000157550010000000022062777160"
KEY_DRAFT = "35200159594315000157550010000000032062777169"
KEY_UNKNOWN = "35200159594315000157550010000000042062777168"
KEY_NOT_PERFORMED = "35200159594315000157550010000000052062777167"


@tagged("post_install", "-at_install")
class TestDfeManifestationFilter(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.documents = cls.env["l10n_br_fiscal_dfe.document"]
        cls.acknowledged = cls._document(KEY_ACK)
        cls.confirmed = cls._document(KEY_FINAL)
        cls.draft_only = cls._document(KEY_DRAFT)
        cls.unknown = cls._document(KEY_UNKNOWN)
        cls.not_performed = cls._document(KEY_NOT_PERFORMED)
        Event = cls.env["l10n_br_nfe.md_event"]
        Event.create(
            {
                "company_id": cls.company.id,
                "access_key": KEY_ACK,
                "event_type": "ciente",
                "state": "done",
            }
        )
        Event.create(
            {
                "company_id": cls.company.id,
                "access_key": KEY_FINAL,
                "event_type": "ciente",
                "state": "done",
            }
        )
        Event.create(
            {
                "company_id": cls.company.id,
                "access_key": KEY_FINAL,
                "event_type": "confirmado",
                "state": "done",
            }
        )
        Event.create(
            {
                "company_id": cls.company.id,
                "access_key": KEY_DRAFT,
                "event_type": "desconhecido",
                "state": "draft",
            }
        )
        Event.create(
            {
                "company_id": cls.company.id,
                "access_key": KEY_UNKNOWN,
                "event_type": "desconhecido",
                "state": "done",
            }
        )
        Event.create(
            {
                "company_id": cls.company.id,
                "access_key": KEY_NOT_PERFORMED,
                "event_type": "nao_realizado",
                "state": "done",
            }
        )

    @classmethod
    def _document(cls, access_key):
        return cls.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": access_key,
                "company_id": cls.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
            }
        )

    def test_filters_follow_the_latest_registered_manifestation(self):
        self.assertIn(
            self.acknowledged,
            self.documents.search([("manifestation_status", "=", "ciente")]),
        )
        self.assertNotIn(
            self.confirmed,
            self.documents.search([("manifestation_status", "=", "ciente")]),
        )
        self.assertIn(
            self.confirmed,
            self.documents.search([("manifestation_status", "=", "confirmado")]),
        )
        self.assertIn(
            self.draft_only,
            self.documents.search([("manifestation_status", "=", "sem_manifestacao")]),
        )
        self.assertNotIn(
            self.draft_only,
            self.documents.search([("manifestation_status", "=", "desconhecido")]),
        )
        self.assertNotIn(
            self.acknowledged,
            self.documents.search([("manifestation_status", "=", "sem_manifestacao")]),
        )
        self.assertIn(
            self.unknown,
            self.documents.search([("manifestation_status", "=", "desconhecido")]),
        )
        self.assertIn(
            self.not_performed,
            self.documents.search([("manifestation_status", "=", "nao_realizado")]),
        )
        arch = self.env.ref(
            "l10n_br_nfe_dfe.l10n_br_fiscal_dfe_document_search_nfe"
        ).arch
        self.assertIn('name="manifestation_none"', arch)
        self.assertIn('name="manifestation_not_performed"', arch)

    def test_manifestation_search_covers_the_other_operators(self):
        acknowledged_or_confirmed = self.documents.search(
            [("manifestation_status", "in", ["ciente", "confirmado"])]
        )
        self.assertIn(self.acknowledged, acknowledged_or_confirmed)
        self.assertIn(self.confirmed, acknowledged_or_confirmed)
        self.assertNotIn(self.draft_only, acknowledged_or_confirmed)
        pending_or_acknowledged = self.documents.search(
            [("manifestation_status", "in", ["sem_manifestacao", "ciente"])]
        )
        self.assertIn(self.draft_only, pending_or_acknowledged)
        self.assertIn(self.acknowledged, pending_or_acknowledged)
        self.assertNotIn(self.confirmed, pending_or_acknowledged)
        not_acknowledged = self.documents.search(
            [("manifestation_status", "!=", "ciente")]
        )
        self.assertNotIn(self.acknowledged, not_acknowledged)
        self.assertIn(self.confirmed, not_acknowledged)
        self.assertIn(self.draft_only, not_acknowledged)
        neither_ack_nor_confirmed = self.documents.search(
            [("manifestation_status", "not in", ["ciente", "confirmado"])]
        )
        self.assertIn(self.draft_only, neither_ack_nor_confirmed)
        self.assertIn(self.unknown, neither_ack_nor_confirmed)
        self.assertNotIn(self.acknowledged, neither_ack_nor_confirmed)
        self.assertNotIn(self.confirmed, neither_ack_nor_confirmed)
        self.assertIs(
            self.documents._search_manifestation_status("like", "ciente"),
            NotImplemented,
        )
