# Copyright 2026 Akretion
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl-3.0.en.html).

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
        self.assertTrue(document.need_validation)

    def test_confirm_blocks_when_line_needs_validation(self):
        document = self._create_document()
        document.fiscal_line_ids.fiscal_review = True
        with self.assertRaises(ValidationError):
            document.action_document_confirm()

    def test_confirm_allowed_when_no_validation_needed(self):
        document = self._create_document()
        document.action_document_confirm()
        self.assertNotEqual(document.state_edoc, "em_digitacao")

    def test_non_fiscal_user_creation_defaults_to_review(self):
        non_fiscal_user = self.env["res.users"].create(
            {
                "name": "Non fiscal user",
                "login": "non_fiscal_user",
                "groups_id": [Command.set([self.env.ref("base.group_user").id])],
            }
        )
        product = (
            self.env["product.template"]
            .with_user(non_fiscal_user)
            .create({"name": "Product created by a non-fiscal user"})
        )
        self.assertTrue(product.fiscal_review)
