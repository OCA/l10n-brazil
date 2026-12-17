# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

from unittest.mock import patch

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestLineValidation(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.partner = cls.env.ref("l10n_br_base.res_partner_akretion")
        cls.product = cls.env.ref("product.product_product_6")
        cls.uom = cls.env.ref("uom.product_uom_unit")
        cls.document_type = cls.env.ref("l10n_br_fiscal.document_55")
        cls.operation = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.operation_line = cls.env.ref("l10n_br_fiscal.fo_compras_compras")
        # A fiscal user who is NOT a manager, hence not a reviewer.
        cls.fiscal_user = cls.env["res.users"].create(
            {
                "name": "Fiscal user (not manager)",
                "login": "fiscal_user_no_manager",
                "groups_id": [
                    Command.set(
                        [
                            cls.env.ref("base.group_user").id,
                            cls.env.ref("l10n_br_fiscal.group_user").id,
                        ]
                    )
                ],
            }
        )

    def _create_document(self, imported=False):
        return self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": self.document_type.id,
                "document_serie": "1",
                "document_number": "4909",
                "issuer": "partner",
                "partner_id": self.partner.id,
                "fiscal_operation_id": self.operation.id,
                "fiscal_operation_type": "in",
                "imported_document": imported,
                "fiscal_line_ids": [
                    Command.create(
                        {
                            "name": "Imported purchase line",
                            "product_id": self.product.id,
                            "uom_id": self.uom.id,
                            "quantity": 1,
                            "price_unit": 210.0,
                            "fiscal_operation_type": "in",
                            "fiscal_operation_id": self.operation.id,
                            "fiscal_operation_line_id": self.operation_line.id,
                        }
                    )
                ],
            }
        )

    def test_line_flag_aggregates_to_document_need_validation(self):
        document = self._create_document()
        self.assertFalse(document.need_validation)
        document.fiscal_line_ids.fiscal_review = True
        # ``need_validation`` has no ``@api.depends`` and is cached on first
        # access; drop the cache so it reflects the marker just written.
        document.invalidate_recordset(["need_validation"])
        self.assertTrue(document.need_validation)

    def test_confirm_blocks_when_line_needs_validation(self):
        document = self._create_document()
        document.fiscal_line_ids.fiscal_review = True
        document.invalidate_recordset(["need_validation"])
        self.assertTrue(document.need_validation)
        # A fiscal user who is not a manager is not a reviewer: confirming a
        # document that needs a review must be blocked.
        with self.assertRaisesRegex(ValidationError, "needs to be validated"):
            document.with_user(self.fiscal_user).action_document_confirm()

    def test_confirm_allowed_when_no_validation_needed(self):
        document = self._create_document()
        document.action_document_confirm()
        self.assertNotEqual(document.state_edoc, "em_digitacao")

    def test_import_warning_event_flags_review(self):
        document = self._create_document(imported=True)
        self.assertFalse(document.fiscal_review)
        # request_validation() notifies the reviewers through the chatter,
        # which depends on the mail/portal setup: what matters here is that a
        # warning event (not only created/skipped ones) flags the document.
        with patch.object(type(document), "request_validation") as request:
            document._spec_import_review(
                [
                    {
                        "model": False,
                        "kind": "warning",
                        "res_id": 0,
                        "message": "item 1: PIS not linked",
                    }
                ]
            )
        request.assert_called_once()
        self.assertTrue(document.fiscal_review)
        document.invalidate_recordset(["need_validation"])
        self.assertTrue(document.need_validation)
