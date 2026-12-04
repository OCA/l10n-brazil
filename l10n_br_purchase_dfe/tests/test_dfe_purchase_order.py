# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import file_open
from odoo.tools.misc import mute_logger


@tagged("post_install", "-at_install")
class TestDfePurchaseOrder(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        if cls.company.country_id.code != "BR":
            cls.company.country_id = cls.env.ref("base.br")
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "DF-e Supplier",
                "company_id": False,
                "is_company": True,
            }
        )
        cls.product = cls.env["product.product"].create(
            {
                "name": "Inbox item",
                "purchase_ok": True,
                "type": "consu",
                "standard_price": 1.0,
            }
        )
        cls.document = cls.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": "35200131282204000196550010000000912062777169",
                "company_id": cls.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "document_number": "91001",
                "partner_id": cls.partner.id,
            }
        )

    def _wizard(self, price_unit=25.0, quantity=2.0):
        return self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": self.document.id,
                "partner_id": self.partner.id,
                "fiscal_operation_id": False,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "name": "XML description",
                            "quantity": quantity,
                            "uom_id": self.product.uom_po_id.id,
                            "price_unit": price_unit,
                        },
                    )
                ],
            }
        )

    def test_confirm_creates_one_linked_order(self):
        action = self._wizard().action_confirm()
        order = self.env["purchase.order"].browse(action["res_id"])
        self.assertEqual(order.dfe_document_id, self.document)
        self.assertEqual(order.partner_id, self.partner)
        self.assertEqual(order.partner_ref, "91001")
        self.assertEqual(order.origin, self.document.access_key)
        self.assertEqual(order.state, "draft")
        self.assertEqual(order.order_line.product_qty, 2.0)
        self.assertEqual(order.order_line.price_unit, 25.0)
        self.assertEqual(order.order_line.name, "XML description")
        self.assertEqual(self.document.utilization, "linked")
        self.assertEqual(self.document.purchase_order_id, order)

        again = self.document.action_generate_purchase_order()
        self.assertEqual(again["res_id"], order.id)
        self.assertEqual(
            self.env["purchase.order"].search_count(
                [("dfe_document_id", "=", self.document.id)]
            ),
            1,
        )

    def test_cancelling_the_order_returns_the_document_to_available(self):
        order = self.env["purchase.order"].browse(
            self._wizard().action_confirm()["res_id"]
        )
        order.button_cancel()
        self.assertEqual(order.state, "cancel")
        self.assertFalse(self.document.purchase_order_id)
        self.assertEqual(self.document.utilization, "available")

    def test_a_cancelled_source_cannot_generate_an_order(self):
        self.document.document_state = "3"
        with self.assertRaises(UserError):
            self.document.action_generate_purchase_order()

    def test_the_preview_reuses_the_imported_fiscal_line(self):
        document_type = self.env.ref(
            "l10n_br_fiscal.document_55", raise_if_not_found=False
        )
        if not document_type:
            self.skipTest("fiscal document data is not installed")
        key = "35200131282204000196550010000000912062777170"
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "document_number": "91002",
            }
        )
        fiscal = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": document_type.id,
                "document_serie": "1",
                "document_number": "91002",
                "document_key": key,
                "issuer": "partner",
                "partner_id": self.partner.id,
                "imported_document": True,
                "fiscal_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Imported service",
                            "quantity": 1.0,
                            "price_unit": 11464.32,
                        }
                    )
                ],
            }
        )
        # The fiscal compute replaces the imported price while the line
        # is created. The import writes it back afterwards.
        fiscal.fiscal_line_ids.price_unit = 11464.32
        wizard = (
            self.env["l10n_br_fiscal_dfe.purchase.wizard"]
            .with_context(default_dfe_document_id=inbox.id)
            .create({})
        )
        self.assertEqual(wizard.partner_id, self.partner)
        self.assertEqual(len(wizard.line_ids), 1)
        self.assertEqual(wizard.line_ids.product_id, self.product)
        self.assertEqual(wizard.line_ids.quantity, 1.0)
        self.assertEqual(wizard.line_ids.price_unit, 11464.32)

    def test_import_purchase_order_reuses_the_bill_product(self):
        document_type = self.env.ref(
            "l10n_br_fiscal.document_55", raise_if_not_found=False
        )
        if not document_type:
            self.skipTest("fiscal document data is not installed")
        key = "35200131282204000196550010000000912062777171"
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "document_number": "91003",
            }
        )
        fiscal = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": document_type.id,
                "document_serie": "1",
                "document_number": "91003",
                "document_key": key,
                "issuer": "partner",
                "partner_id": self.partner.id,
                "imported_document": True,
                "fiscal_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Imported service",
                            "quantity": 1.0,
                            "price_unit": 80.0,
                        }
                    )
                ],
            }
        )
        fiscal.fiscal_line_ids.price_unit = 80.0
        move = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.partner.id,
                "company_id": self.company.id,
                "fiscal_document_id": fiscal.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Imported service",
                            "quantity": 1.0,
                            "price_unit": 80.0,
                        }
                    )
                ],
            }
        )
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "document_key": key,
                "issuer_cnpj": "31.282.204/0001-96",
            }
        )
        # Keep the purchase order on the commercial price. The company
        # purchase operation is not what this test is checking.
        self.company.purchase_fiscal_operation_id = False
        action = wizard.action_import_purchase_order()
        order = self.env["purchase.order"].browse(action["res_id"])
        self.assertEqual(order.dfe_document_id, inbox)
        self.assertEqual(order.partner_id, self.partner)
        self.assertEqual(order.order_line.product_id, self.product)
        self.assertEqual(order.order_line.price_unit, 80.0)
        self.assertEqual(move.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertEqual(
            self.env["account.move"].search_count(
                [("fiscal_document_id", "=", fiscal.id), ("state", "!=", "cancel")]
            ),
            1,
        )

    def test_confirm_refuses_a_line_without_a_product(self):
        wizard = self._wizard()
        wizard.line_ids.product_id = False
        with self.assertRaises(UserError):
            wizard.action_confirm()
        self.assertFalse(self.document.purchase_order_id)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_the_preview_reads_the_nfe_xml(self):
        nfe = self.env["ir.module.module"].search(
            [("name", "=", "l10n_br_nfe"), ("state", "=", "installed")],
            limit=1,
        )
        if not nfe:
            self.skipTest("l10n_br_nfe is not installed")
        product = self.env["product.product"].search(
            [("default_code", "=", "E-COM11")], limit=1
        )
        if not product:
            product = self.product
            product.default_code = "E-COM11"
        issuer = self.env["res.partner"].create(
            {
                "name": "Empresa Simples Nacional",
                "vat": "59.594.315/0001-57",
                "is_company": True,
            }
        )
        with file_open(
            "l10n_br_nfe/tests/nfe/v4_00/leiauteNFe/"
            "NFe35200159594315000157550010000000012062777161.xml",
            "rb",
        ) as handle:
            xml = handle.read()
        document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": "35200159594315000157550010000000012062777161",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "partner_id": issuer.id,
            }
        )
        attachment = self.env["ir.attachment"].create(
            {
                "name": "nfe.xml",
                "datas": base64.b64encode(xml),
                "mimetype": "application/xml",
            }
        )
        self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "dfe_document_id": document.id,
                "access_key": document.access_key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_type_dfe": "complete",
                "attachment_id": attachment.id,
                "nsu": "1",
            }
        )
        wizard = (
            self.env["l10n_br_fiscal_dfe.purchase.wizard"]
            .with_context(default_dfe_document_id=document.id)
            .create({})
        )
        self.assertEqual(wizard.partner_id, issuer)
        self.assertEqual(len(wizard.line_ids), 1)
        self.assertEqual(wizard.line_ids.product_id, product)
        self.assertEqual(wizard.line_ids.quantity, 1.0)
        self.assertEqual(wizard.line_ids.price_unit, 140.0)
        self.assertIn("Cabinet with Doors", wizard.line_ids.name)
