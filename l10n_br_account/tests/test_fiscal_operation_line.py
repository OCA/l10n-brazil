# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestFiscalOperationLine(TransactionCase):
    def test_line_with_the_partner_fiscal_position_wins(self):
        operation = self.env["l10n_br_fiscal.operation"].create(
            {
                "code": "TESTFPOS",
                "name": "Test Operation Fiscal Position",
                "fiscal_operation_type": "out",
                "fiscal_type": "sale",
                "state": "approved",
            }
        )
        generic, specific = self.env["l10n_br_fiscal.operation.line"].create(
            [
                {"fiscal_operation_id": operation.id, "name": name, "state": "approved"}
                for name in ("Generic", "Specific")
            ]
        )
        specific.fiscal_position_id = self.env["account.fiscal.position"].create(
            {"name": "Foreign customer"}
        )
        partner = self.env.ref("l10n_br_base.res_partner_akretion")
        product = self.env.ref("product.product_product_1")
        definition = operation.line_definition(self.env.company, partner, product)
        self.assertEqual(definition, generic)
        partner.property_account_position_id = specific.fiscal_position_id
        definition = operation.line_definition(self.env.company, partner, product)
        self.assertEqual(definition, specific)
