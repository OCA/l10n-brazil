# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
from unittest.mock import patch

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools import file_open
from odoo.tools.misc import formatLang, mute_logger

SUPPLIER_CNPJ = "59594315000157"
ISSUER_CNPJ = "31282204000196"


def _nfe_access_key(cnpj, number, random_code="00000001"):
    """44-digit NF-e key whose check digit matches the first 43 digits.

    The full suite validates ``document_key`` with ``ChaveEdoc``. A key
    that is only stored on the DF-e inbox is not checked there.
    """
    body = f"352001{cnpj}55001{int(number):09d}2{random_code}"
    weights = [2, 3, 4, 5, 6, 7, 8, 9]
    total = 0
    for index, digit in enumerate(reversed(body)):
        total += int(digit) * weights[index % 8]
    rest = total % 11
    check = 0 if rest < 2 else 11 - rest
    return body + str(check)


def _service_nfse_xml(access_key, number="91006", amount="20.00"):
    """National NFS-e whose ISS rate is 2%, with no fiscal document yet."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse">
  <infNFSe Id="NFS{access_key}">
    <nNFSe>{number}</nNFSe>
    <dhProc>2026-03-15T12:00:00-03:00</dhProc>
    <cLocIncid>3550308</cLocIncid>
    <emit>
      <CNPJ>{ISSUER_CNPJ}</CNPJ>
      <xNome>DF-e Supplier</xNome>
    </emit>
    <valores>
      <vBC>{amount}</vBC>
      <pAliqAplic>2.00</pAliqAplic>
      <vISSQN>0.40</vISSQN>
      <vLiq>{amount}</vLiq>
    </valores>
    <DPS>
      <infDPS>
        <dhEmi>2026-03-15T12:00:00-03:00</dhEmi>
        <serie>1</serie>
        <nDPS>{number}</nDPS>
        <prest>
          <CNPJ>{ISSUER_CNPJ}</CNPJ>
          <xNome>DF-e Supplier</xNome>
        </prest>
        <serv>
          <cServ>
            <cTribNac>010101</cTribNac>
            <xDescServ>Consulting</xDescServ>
          </cServ>
        </serv>
        <valores>
          <vServPrest><vServ>{amount}</vServ></vServPrest>
        </valores>
      </infDPS>
    </DPS>
  </infNFSe>
</NFSe>
""".encode()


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
                "access_key": _nfe_access_key(ISSUER_CNPJ, "91001"),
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
        self.assertEqual(order.order_line.partner_order, order.name)
        self.assertEqual(order.order_line.partner_order_line, "1")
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

    def test_the_linked_filter_excludes_an_open_order_from_available(self):
        self._wizard().action_confirm()
        documents = self.env["l10n_br_fiscal_dfe.document"]
        self.assertIn(self.document, documents.search([("utilization", "=", "linked")]))
        self.assertNotIn(
            self.document, documents.search([("utilization", "=", "available")])
        )
        self.assertNotIn(
            self.document, documents.search([("utilization", "=", "posted")])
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
        key = _nfe_access_key(ISSUER_CNPJ, "91002")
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
        key = _nfe_access_key(ISSUER_CNPJ, "91003")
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

    def test_the_purchase_order_keeps_the_dfe_tax_rates(self):
        document_type = self.env.ref(
            "l10n_br_fiscal.document_55", raise_if_not_found=False
        )
        issqn = self.env.ref("l10n_br_fiscal.tax_issqn_2", raise_if_not_found=False)
        if not document_type or not issqn:
            self.skipTest("fiscal tax data is not installed")
        key = _nfe_access_key(ISSUER_CNPJ, "91004")
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "document_number": "91004",
            }
        )
        operation = self.env.ref("l10n_br_fiscal.fo_compras", raise_if_not_found=False)
        if operation:
            self.company.purchase_fiscal_operation_id = operation
        fiscal = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": document_type.id,
                "document_serie": "1",
                "document_number": "91004",
                "document_key": key,
                "issuer": "partner",
                "partner_id": self.partner.id,
                "fiscal_operation_id": operation.id if operation else False,
                "imported_document": True,
                "fiscal_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Imported service",
                            "quantity": 1.0,
                            "price_unit": 17682.31,
                            "fiscal_operation_id": operation.id if operation else False,
                        }
                    )
                ],
            }
        )
        fiscal.fiscal_line_ids.write(
            {
                "price_unit": 17682.31,
                "fiscal_tax_ids": [Command.set(issqn.ids)],
            }
        )
        self.assertEqual(fiscal.fiscal_line_ids.fiscal_tax_ids, issqn)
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
                            "price_unit": 17682.31,
                            "fiscal_document_line_id": fiscal.fiscal_line_ids.id,
                        }
                    )
                ],
            }
        )
        self.assertEqual(move.fiscal_document_id, fiscal)
        emission = fields.Datetime.to_datetime("2026-03-15 15:00:00")
        inbox.document_emission_date = emission
        fiscal.document_date = fields.Datetime.to_datetime("2026-01-01 08:00:00")
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "document_key": key,
                "issuer_cnpj": "31.282.204/0001-96",
            }
        )
        action = wizard.action_import_purchase_order()
        order = self.env["purchase.order"].browse(action["res_id"])
        self.assertEqual(order.dfe_document_id, inbox)
        self.assertEqual(order.date_order, emission)
        self.assertEqual(order.order_line.date_planned, emission)
        self.assertEqual(order.order_line.fiscal_tax_ids, issqn)
        self.assertAlmostEqual(order.order_line.price_unit, 17682.31)

    def test_the_generated_order_keeps_the_dfe_tax_rates(self):
        document_type = self.env.ref(
            "l10n_br_fiscal.document_55", raise_if_not_found=False
        )
        issqn = self.env.ref("l10n_br_fiscal.tax_issqn_2", raise_if_not_found=False)
        if not document_type or not issqn:
            self.skipTest("fiscal tax data is not installed")
        key = _nfe_access_key(ISSUER_CNPJ, "91005")
        inbox = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "document_number": "91005",
                "partner_id": self.partner.id,
            }
        )
        operation = self.env.ref("l10n_br_fiscal.fo_compras", raise_if_not_found=False)
        if operation:
            self.company.purchase_fiscal_operation_id = operation
        fiscal = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": document_type.id,
                "document_serie": "1",
                "document_number": "91005",
                "document_key": key,
                "issuer": "partner",
                "partner_id": self.partner.id,
                "fiscal_operation_id": operation.id if operation else False,
                "imported_document": True,
                "fiscal_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Imported service",
                            "quantity": 1.0,
                            "price_unit": 17682.31,
                            "fiscal_operation_id": operation.id if operation else False,
                        }
                    )
                ],
            }
        )
        fiscal.fiscal_line_ids.write(
            {
                "price_unit": 17682.31,
                "fiscal_tax_ids": [Command.set(issqn.ids)],
            }
        )
        wizard = (
            self.env["l10n_br_fiscal_dfe.purchase.wizard"]
            .with_context(default_dfe_document_id=inbox.id)
            .create({})
        )
        action = wizard.action_confirm()
        order = self.env["purchase.order"].browse(action["res_id"])
        self.assertEqual(order.order_line.fiscal_tax_ids, issqn)
        self.assertAlmostEqual(order.order_line.price_unit, 17682.31)

    def test_the_purchase_order_uses_the_document_emission_date(self):
        emission = fields.Datetime.to_datetime("2026-03-15 15:00:00")
        self.document.document_emission_date = emission
        order = self.env["purchase.order"].browse(
            self._wizard().action_confirm()["res_id"]
        )
        self.assertEqual(order.date_order, emission)
        self.assertEqual(order.order_line.date_planned, emission)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_the_generated_order_keeps_the_xml_tax_without_a_fiscal_document(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        issqn = self.env.ref("l10n_br_fiscal.tax_issqn_2", raise_if_not_found=False)
        if not hasattr(import_wizard, "_nfse_tax_vals") or not issqn:
            self.skipTest("national NFS-e import is not installed")
        if "nfse_import_product_id" not in self.company._fields:
            self.skipTest("national NFS-e import is not installed")
        service = self.env["product.product"].create(
            {
                "name": "XML service",
                "type": "service",
                "purchase_ok": True,
            }
        )
        self.company.nfse_import_product_id = service
        operation = self.env.ref("l10n_br_fiscal.fo_compras", raise_if_not_found=False)
        if operation:
            self.company.purchase_fiscal_operation_id = operation
        emission = fields.Datetime.to_datetime("2026-03-15 15:00:00")
        document = self._inbox(
            "8" * 50,
            self.partner,
            "91006",
            content=_service_nfse_xml("8" * 50),
        )
        document.document_emission_date = emission
        self.assertFalse(document.fiscal_document_id)
        wizard = (
            self.env["l10n_br_fiscal_dfe.purchase.wizard"]
            .with_context(default_dfe_document_id=document.id)
            .create({})
        )
        self.assertEqual(len(wizard.line_ids), 1)
        self.assertEqual(wizard.line_ids.product_id, service)
        self.assertEqual(wizard.line_ids.name, "Consulting")
        if not wizard.partner_id:
            wizard.partner_id = self.partner
        action = wizard.action_confirm()
        order = self.env["purchase.order"].browse(action["res_id"])
        self.assertFalse(document.fiscal_document_id)
        self.assertEqual(order.date_order, emission)
        self.assertEqual(order.order_line.date_planned, emission)
        self.assertEqual(order.order_line.fiscal_tax_ids, issqn)
        self.assertAlmostEqual(order.order_line.price_unit, 20.0)

    def test_an_nfe_preview_keeps_the_icms_rate(self):
        if "l10n_br_nfe.import_xml.products" not in self.env:
            self.skipTest("l10n_br_nfe is not installed")
        icms = self.env.ref("l10n_br_fiscal.tax_icms_18", raise_if_not_found=False)
        document_type = self.env.ref(
            "l10n_br_fiscal.document_55", raise_if_not_found=False
        )
        if not icms or not document_type:
            self.skipTest("fiscal tax data is not installed")
        bare = self.env["l10n_br_fiscal.document.import.wizard"].new({})
        self.assertEqual(bare._dfe_purchase_line_taxes(), [])
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "document_type_id": document_type.id,
            }
        )
        self.assertEqual(wizard.document_type, "55")
        self.assertEqual(wizard._dfe_purchase_line_taxes(), [])
        self.assertEqual(wizard._percent_amount(""), 0.0)
        self.assertEqual(wizard._percent_amount("nope"), 0.0)
        self.assertEqual(wizard._percent_amount("18,5"), 18.5)
        self.env["l10n_br_nfe.import_xml.products"].create(
            {
                "import_xml_id": wizard.id,
                "icms_percent": "18.00",
                "ipi_percent": "0",
            }
        )
        parsed = wizard._dfe_purchase_line_taxes()
        self.assertEqual(parsed, [icms])
        linked = wizard._taxes_from_commands(
            [Command.link(icms.id), Command.set(icms.ids)]
        )
        self.assertEqual(linked, icms)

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
        issuer = self._supplier()
        # Demo data already imports this fixture key, with the customer as
        # partner. The preview would read that document instead of the XML.
        key = _nfe_access_key(SUPPLIER_CNPJ, "99001")
        with file_open(
            "l10n_br_nfe/tests/nfe/v4_00/leiauteNFe/"
            "NFe35200159594315000157550010000000012062777161.xml",
            "rb",
        ) as handle:
            xml = handle.read()
        document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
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

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_the_vendor_bill_is_created_from_the_nfe_xml(self):
        nfe = self.env["ir.module.module"].search(
            [("name", "=", "l10n_br_nfe"), ("state", "=", "installed")],
            limit=1,
        )
        if not nfe:
            self.skipTest("l10n_br_nfe is not installed")
        if not self.company.vat:
            self.company.vat = "31.282.204/0001-96"
        product = self.env["product.product"].search(
            [("default_code", "=", "E-COM11")], limit=1
        )
        if not product:
            product = self.product
            product.default_code = "E-COM11"
        supplier = self._supplier()
        # The fixture key is already a demo fiscal document. A new key in
        # the XML is what makes this import create the document.
        key = _nfe_access_key(SUPPLIER_CNPJ, "99002")
        fixture = "35200159594315000157550010000000012062777161"
        with file_open(
            f"l10n_br_nfe/tests/nfe/v4_00/leiauteNFe/NFe{fixture}.xml",
            "rb",
        ) as handle:
            xml = handle.read()
        xml = xml.replace(fixture.encode(), key.encode())
        xml = xml.replace(b"<cDV>1</cDV>", f"<cDV>{key[-1]}</cDV>".encode())
        self.assertEqual(
            self.env["l10n_br_fiscal.document"].search_count(
                [("document_key", "=", key)]
            ),
            0,
        )
        document = self._inbox(key, supplier, "99002", content=xml)
        order = self._purchase_order(
            supplier,
            [self._purchase_line(product, price=10.0)],
            confirm=True,
        )
        order.action_import_dfe_bill(document)
        self.assertEqual(order.dfe_document_id, document)
        bill = self.env["account.move"].search(
            [
                ("invoice_line_ids.purchase_line_id", "=", order.order_line.id),
                ("state", "!=", "cancel"),
            ]
        )
        self.assertEqual(len(bill), 1)
        self.assertEqual(bill.invoice_line_ids.product_id, product)
        self.assertAlmostEqual(bill.invoice_line_ids.price_unit, 140.0)
        self.assertFalse(order.dfe_line_warning)
        fiscal = bill.fiscal_document_id
        self.assertEqual((fiscal.document_key or "").replace(" ", ""), key)

    def _supplier(self):
        """Partner of the sample NF-e CNPJ.

        The demo database already has Empresa Simples Nacional on this
        CNPJ, so the full suite cannot create a second one.
        """
        partner = self.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", SUPPLIER_CNPJ)],
            limit=1,
        )
        if partner:
            return partner
        return self.env["res.partner"].create(
            {
                "name": "Candidate supplier",
                "vat": "59.594.315/0001-57",
                "country_id": self.env.ref("base.br").id,
                "is_company": True,
            }
        )

    def _inbox(self, key, partner, number, state="1", vat=None, content=b"<nfe/>"):
        document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": state,
                "document_number": number,
                "vat": vat,
            }
        )
        if partner and document.partner_id != partner:
            document.partner_id = partner
        attachment = self.env["ir.attachment"].create(
            {
                "name": f"{number}.xml",
                "datas": base64.b64encode(content),
                "mimetype": "application/xml",
            }
        )
        self.env["l10n_br_fiscal_dfe.dfe"].create(
            {
                "dfe_document_id": document.id,
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_type_dfe": "complete",
                "attachment_id": attachment.id,
                "nsu": number,
            }
        )
        return document

    def _purchase_order(self, partner, lines, confirm=False):
        self.company.purchase_fiscal_operation_id = False
        order = (
            self.env["purchase.order"]
            .with_company(self.company)
            .create(
                {
                    "partner_id": partner.id,
                    "company_id": self.company.id,
                    "fiscal_operation_id": False,
                    "order_line": [Command.create(line) for line in lines],
                }
            )
        )
        if confirm:
            order.button_confirm()
        return order

    def _purchase_line(self, product, price=80.0, xped=None, item=None):
        values = {
            "product_id": product.id,
            "name": product.display_name,
            "product_qty": 1.0,
            "price_unit": price,
            "product_uom": product.uom_po_id.id,
            "date_planned": fields.Datetime.now(),
            "fiscal_operation_id": False,
        }
        if xped:
            values["partner_order"] = xped
        if item:
            values["partner_order_line"] = item
        return values

    def _fiscal_document(self, key, partner, number, lines):
        document_type = self.env.ref(
            "l10n_br_fiscal.document_55", raise_if_not_found=False
        )
        if not document_type:
            self.skipTest("fiscal document data is not installed")
        operation = self.company.purchase_fiscal_operation_id or self.env.ref(
            "l10n_br_fiscal.fo_compras"
        )
        fiscal = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "document_type_id": document_type.id,
                "document_serie": "1",
                "document_number": number,
                "document_key": key,
                "issuer": "partner",
                "partner_id": partner.id,
                "document_date": fields.Date.today(),
                "fiscal_operation_id": operation.id,
                "imported_document": True,
                "fiscal_line_ids": [
                    Command.create(dict(line, fiscal_operation_id=operation.id))
                    for line in lines
                ],
            }
        )
        for line, values in zip(fiscal.fiscal_line_ids, lines, strict=True):
            line.price_unit = values["price_unit"]
        return fiscal

    def test_the_purchase_order_lists_the_supplier_documents(self):
        supplier = self._supplier()
        other = self.env["res.partner"].create(
            {
                "name": "Other supplier",
                "is_company": True,
                "country_id": self.env.ref("base.br").id,
            }
        )
        key = "352001595943150001575500100000009120000001"
        own = self._inbox(key, supplier, "92001")
        cancelled = self._inbox(
            "352001595943150001575500100000009120000002",
            supplier,
            "92002",
            state="3",
        )
        foreign = self._inbox(
            "352001999999999999995500100000009120000003",
            other,
            "92003",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        candidates = order.dfe_candidate_ids
        self.assertIn(own, candidates)
        self.assertIn(cancelled, candidates)
        self.assertNotIn(foreign, candidates)
        self.assertTrue(cancelled.dfe_bill_block_reason)
        self.assertFalse(own.dfe_bill_block_reason)
        self.assertEqual(order.dfe_preselected_id, own)
        self.assertEqual(order.dfe_candidate_count, 2)
        self.assertEqual(order.dfe_eligible_count, 1)
        self.assertEqual(order.dfe_preselected_type, "NF-e")
        self.assertEqual(order.dfe_preselected_serie, own.serie)
        self.assertEqual(order.dfe_preselected_number, "92001")
        own.invalidate_recordset(["dfe_bill_block_reason", "dfe_is_preselected"])
        self.assertTrue(
            own.with_context(
                dfe_purchase_order_id=order.id,
                dfe_preselected_id=own.id,
            ).dfe_is_preselected
        )
        linked = self._inbox(
            "352001595943150001575500100000009120000004",
            supplier,
            "92004",
        )
        self._purchase_order(
            supplier, [self._purchase_line(self.product)]
        ).dfe_document_id = linked
        order.invalidate_recordset(["dfe_candidate_ids", "dfe_preselected_id"])
        self.assertIn(linked, order.dfe_candidate_ids)
        self.assertTrue(linked.dfe_bill_block_reason)
        self.assertEqual(order.dfe_preselected_id, own)
        by_vat = self._inbox(
            "352001000000000000005500100000009120000005",
            False,
            "92005",
            vat="59.594.315/0001-57",
        )
        order.invalidate_recordset(
            [
                "dfe_candidate_ids",
                "dfe_preselected_id",
                "dfe_candidate_count",
                "dfe_eligible_count",
            ]
        )
        self.assertFalse(by_vat.partner_id)
        self.assertIn(by_vat, order.dfe_candidate_ids)
        self.assertFalse(order.dfe_preselected_id)
        self.assertEqual(order.dfe_eligible_count, 2)
        self.assertEqual(order.dfe_candidate_count, 4)
        action = order.action_view_dfe_candidates()
        self.assertEqual(action["target"], "new")
        self.assertEqual(action["context"]["purchase_order_id"], order.id)
        self.assertEqual(action["context"]["dialog_size"], "extra-large")
        self.assertEqual(set(action["domain"][0][2]), set(order.dfe_candidate_ids.ids))

    def test_a_draft_purchase_order_does_not_import_the_bill(self):
        supplier = self._supplier()
        key = "352001595943150001575500100000009120000011"
        document = self._inbox(key, supplier, "92011")
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        with self.assertRaisesRegex(
            UserError, "Confirm the purchase order before importing"
        ):
            order.with_context(lang="en_US").action_import_dfe_bill(document)
        with self.assertRaisesRegex(
            UserError, "Confirm the purchase order before importing"
        ):
            order.with_context(lang="en_US").action_import_preselected_dfe_bill()
        self.assertFalse(order.dfe_document_id)

    def test_the_buyer_links_a_dfe_without_xped_and_keeps_the_lines(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92014"),
            supplier,
            "92014",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        line = order.order_line
        bills_before = self.env["account.move"].search_count(
            [("partner_id", "=", supplier.id), ("move_type", "=", "in_invoice")]
        )
        self.assertTrue(order.dfe_show_link)
        self.assertTrue(order.dfe_show_fill)
        order.action_link_preselected_dfe()
        self.assertEqual(order.dfe_document_id, document)
        self.assertEqual(order.order_line, line)
        self.assertEqual(line.product_id, self.product)
        self.assertEqual(document.utilization, "linked")
        self.assertFalse(order.dfe_show_link)
        self.assertTrue(order.dfe_show_fill)
        self.assertFalse(order.dfe_show_fill_linked)
        self.assertFalse(order.dfe_banner_filled)
        self.assertEqual(
            self.env["account.move"].search_count(
                [("partner_id", "=", supplier.id), ("move_type", "=", "in_invoice")]
            ),
            bills_before,
        )
        listed = document.with_context(
            dfe_purchase_order_id=order.id,
            dfe_purchase_order_state=order.state,
            purchase_order_id=order.id,
        )
        listed.invalidate_recordset(
            ["dfe_show_link", "dfe_show_fill", "dfe_filled", "dfe_filled_label"]
        )
        self.assertFalse(listed.dfe_show_link)
        self.assertTrue(listed.dfe_show_fill)
        self.assertFalse(listed.dfe_filled)
        self.assertFalse(listed.dfe_filled_label)

    def test_a_linked_order_can_import_another_dfe(self):
        supplier = self._supplier()
        linked = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92017"),
            supplier,
            "92017",
        )
        other = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92018"),
            supplier,
            "92018",
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(self.product)], confirm=True
        )
        order.action_link_dfe(linked)
        order.invalidate_recordset(
            [
                "dfe_candidate_ids",
                "dfe_preselected_id",
                "dfe_eligible_count",
                "dfe_candidate_count",
            ]
        )
        listed_other = other.with_context(
            dfe_purchase_order_id=order.id,
            dfe_purchase_order_state=order.state,
            purchase_order_id=order.id,
        )
        listed_linked = linked.with_context(
            dfe_purchase_order_id=order.id,
            dfe_purchase_order_state=order.state,
            purchase_order_id=order.id,
        )
        listed_other.invalidate_recordset(
            ["dfe_bill_block_reason", "dfe_show_import_bill"]
        )
        listed_linked.invalidate_recordset(
            ["dfe_bill_block_reason", "dfe_show_import_bill"]
        )
        self.assertIn(other, order.dfe_candidate_ids)
        self.assertFalse(order.dfe_preselected_id)
        self.assertEqual(order.dfe_eligible_count, 2)
        self.assertFalse(listed_linked.dfe_bill_block_reason)
        self.assertTrue(listed_linked.dfe_show_import_bill)
        self.assertFalse(
            listed_other.with_context(lang="en_US")._get_dfe_bill_block_reason(order)
        )
        self.assertTrue(listed_other.dfe_show_import_bill)
        self.assertEqual(order.dfe_document_id, linked)
        self.assertFalse(order.invoice_ids)

    def test_linking_refuses_another_supplier_and_a_taken_document(self):
        supplier = self._supplier()
        other = self.env["res.partner"].create(
            {"name": "Other DF-e supplier", "is_company": True}
        )
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92015"),
            supplier,
            "92015",
        )
        foreign = self._purchase_order(other, [self._purchase_line(self.product)])
        with self.assertRaisesRegex(UserError, "does not belong"):
            foreign.with_context(lang="en_US").action_link_dfe(document)
        first = self._purchase_order(supplier, [self._purchase_line(self.product)])
        second = self._purchase_order(supplier, [self._purchase_line(self.product)])
        first.action_link_dfe(document)
        with self.assertRaisesRegex(UserError, "already linked"):
            second.with_context(lang="en_US").action_link_dfe(document)
        self.assertFalse(second.dfe_document_id)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_filling_a_draft_writes_the_preview_and_does_not_create_a_bill(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92016"),
            supplier,
            "92016",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        bills_before = self.env["account.move"].search_count(
            [("partner_id", "=", supplier.id), ("move_type", "=", "in_invoice")]
        )
        fiscal_before = self.env["l10n_br_fiscal.document"].search_count(
            [("document_key", "=", document.access_key)]
        )
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": document.id,
                "purchase_order_id": order.id,
                "partner_id": supplier.id,
                "fiscal_operation_id": False,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "name": "XML fill",
                            "quantity": 3.0,
                            "uom_id": self.product.uom_po_id.id,
                            "price_unit": 15.0,
                        },
                    )
                ],
            }
        )
        line = order.order_line
        self.assertIn(
            "updates",
            wizard.with_context(lang="en_US").warning,
        )
        action = wizard.action_confirm()
        self.assertEqual(action["tag"], "soft_reload")
        self.assertEqual(order.dfe_document_id, document)
        self.assertEqual(order.order_line, line)
        self.assertEqual(len(order.order_line), 1)
        self.assertEqual(order.order_line.name, "XML fill")
        self.assertEqual(order.order_line.product_qty, 3.0)
        self.assertEqual(order.order_line.price_unit, 15.0)
        self.assertEqual(order.order_line.partner_order, order.name)
        self.assertEqual(order.order_line.partner_order_line, "1")
        self.assertEqual(order.origin, document.access_key)
        self.assertEqual(
            self.env["account.move"].search_count(
                [("partner_id", "=", supplier.id), ("move_type", "=", "in_invoice")]
            ),
            bills_before,
        )
        self.assertEqual(
            self.env["l10n_br_fiscal.document"].search_count(
                [("document_key", "=", document.access_key)]
            ),
            fiscal_before,
        )
        order.button_confirm()
        with self.assertRaisesRegex(UserError, "still a draft"):
            order.with_context(lang="en_US").action_fill_dfe(document)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_preview_keeps_the_unique_order_product(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        if not hasattr(import_wizard, "_nfse_tax_vals"):
            self.skipTest("national NFS-e import is not installed")
        if "nfse_import_product_id" in self.company._fields:
            self.company.nfse_import_product_id = False
        service = self.env["product.product"].create(
            {
                "name": "Repair Services",
                "type": "service",
                "purchase_ok": True,
            }
        )
        document = self._inbox(
            "7" * 50,
            self.partner,
            "91007",
            content=_service_nfse_xml("7" * 50),
        )
        order = self._purchase_order(self.partner, [self._purchase_line(service)])
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        self.assertEqual(wizard.line_ids.product_id, service)
        self.assertEqual(wizard.line_ids.uom_id, service.uom_po_id)
        self.assertEqual(wizard.line_ids.name, "Consulting")
        self.assertEqual(wizard.line_ids.quantity, 1.0)
        self.assertAlmostEqual(wizard.line_ids.price_unit, 20.0)
        warning = wizard.with_context(lang="en_US").warning
        self.assertIn("updates", warning)
        self.assertIn("keeps the other lines", warning)
        self.assertFalse(wizard.replace_order_lines)

    def _analytic_account(self, name):
        plan = self.env["account.analytic.plan"].create({"name": name})
        return self.env["account.analytic.account"].create(
            {
                "name": name,
                "plan_id": plan.id,
                "company_id": self.company.id,
            }
        )

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_updates_the_unique_line_and_keeps_analytic(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        if not hasattr(import_wizard, "_nfse_tax_vals"):
            self.skipTest("national NFS-e import is not installed")
        if "nfse_import_product_id" in self.company._fields:
            self.company.nfse_import_product_id = False
        service = self.env["product.product"].create(
            {
                "name": "Analytic repair",
                "type": "service",
                "purchase_ok": True,
            }
        )
        document = self._inbox(
            "3" * 50,
            self.partner,
            "91011",
            content=_service_nfse_xml("3" * 50),
        )
        order = self._purchase_order(self.partner, [self._purchase_line(service)])
        line = order.order_line
        analytic = self._analytic_account("Fill unique")
        line.analytic_distribution = {str(analytic.id): 100}
        line.discount = 10.0
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        wizard.action_confirm()
        self.assertEqual(order.order_line, line)
        self.assertEqual(line.product_id, service)
        self.assertEqual(line.name, "Consulting")
        self.assertEqual(line.product_qty, 1.0)
        self.assertAlmostEqual(line.price_unit, 20.0)
        self.assertEqual(line.analytic_distribution, {str(analytic.id): 100})
        self.assertEqual(line.discount, 10.0)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_preview_does_not_guess_among_several_order_lines(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        if not hasattr(import_wizard, "_nfse_tax_vals"):
            self.skipTest("national NFS-e import is not installed")
        if "nfse_import_product_id" in self.company._fields:
            self.company.nfse_import_product_id = False
        first = self.env["product.product"].create(
            {
                "name": "Development",
                "type": "service",
                "purchase_ok": True,
            }
        )
        second = self.env["product.product"].create(
            {
                "name": "Training",
                "type": "service",
                "purchase_ok": True,
            }
        )
        document = self._inbox(
            "6" * 50,
            self.partner,
            "91008",
            content=_service_nfse_xml("6" * 50),
        )
        order = self._purchase_order(
            self.partner,
            [self._purchase_line(first), self._purchase_line(second)],
        )
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        self.assertFalse(wizard.line_ids.product_id)
        self.assertEqual(wizard.line_ids.name, "Consulting")
        self.assertEqual(wizard.line_ids.quantity, 1.0)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_keeps_the_unmatched_line_when_the_preview_covers_one_line(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        if not hasattr(import_wizard, "_nfse_tax_vals"):
            self.skipTest("national NFS-e import is not installed")
        if "nfse_import_product_id" in self.company._fields:
            self.company.nfse_import_product_id = False
        first = self.env["product.product"].create(
            {
                "name": "Unmatched development",
                "type": "service",
                "purchase_ok": True,
            }
        )
        second = self.env["product.product"].create(
            {
                "name": "Unmatched training",
                "type": "service",
                "purchase_ok": True,
            }
        )
        document = self._inbox(
            "2" * 50,
            self.partner,
            "91012",
            content=_service_nfse_xml("2" * 50),
        )
        order = self._purchase_order(
            self.partner,
            [self._purchase_line(first), self._purchase_line(second)],
        )
        previous = order.order_line
        kept = previous.filtered(lambda line: line.product_id == second)
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        wizard.line_ids.product_id = first
        wizard.line_ids.purchase_line_id = previous.filtered(
            lambda line: line.product_id == first
        )
        self.assertFalse(wizard.replace_order_lines)
        wizard.action_confirm()
        self.assertTrue(kept.exists())
        self.assertEqual(len(order.order_line), 2)
        filled = order.order_line.filtered(lambda line: line.product_id == first)
        self.assertEqual(filled.product_id, first)
        self.assertAlmostEqual(filled.price_unit, 20.0)
        self.assertEqual(kept.product_id, second)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_preview_keeps_matching_service_lines_and_quantities(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        if not hasattr(import_wizard, "_nfse_tax_vals"):
            self.skipTest("national NFS-e import is not installed")
        if "nfse_import_product_id" in self.company._fields:
            self.company.nfse_import_product_id = False
        development = self.env["product.product"].create(
            {
                "name": "Development hours",
                "type": "service",
                "purchase_ok": True,
            }
        )
        training = self.env["product.product"].create(
            {
                "name": "Training hours",
                "type": "service",
                "purchase_ok": True,
            }
        )
        document = self._inbox(
            "5" * 50,
            self.partner,
            "91009",
            content=_service_nfse_xml("5" * 50),
        )
        development_line = self._purchase_line(development, price=8.0)
        development_line["product_qty"] = 2.0
        order = self._purchase_order(
            self.partner,
            [development_line, self._purchase_line(training, price=4.0)],
        )
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        lines = wizard.line_ids.sorted(key=lambda line: line.id)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines.mapped("product_id"), development | training)
        self.assertEqual(lines[0].quantity, 2.0)
        self.assertEqual(lines[0].price_unit, 8.0)
        self.assertEqual(lines[1].quantity, 1.0)
        self.assertEqual(lines[1].price_unit, 4.0)
        order_lines = order.order_line.sorted(key=lambda line: (line.sequence, line.id))
        self.assertIn("updates", wizard.with_context(lang="en_US").warning)
        wizard.action_confirm()
        kept_lines = order.order_line.sorted(key=lambda line: (line.sequence, line.id))
        self.assertEqual(kept_lines, order_lines)
        self.assertEqual(len(kept_lines), 2)
        self.assertEqual(kept_lines.mapped("product_id"), development | training)
        self.assertEqual(kept_lines[0].product_qty, 2.0)
        self.assertEqual(kept_lines[0].price_unit, 8.0)
        self.assertEqual(kept_lines[1].product_qty, 1.0)
        self.assertEqual(kept_lines[1].price_unit, 4.0)
        self.assertFalse(order.invoice_ids)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_updates_allocated_lines_and_keeps_analytic(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        if not hasattr(import_wizard, "_nfse_tax_vals"):
            self.skipTest("national NFS-e import is not installed")
        if "nfse_import_product_id" in self.company._fields:
            self.company.nfse_import_product_id = False
        development = self.env["product.product"].create(
            {
                "name": "Analytic development",
                "type": "service",
                "purchase_ok": True,
            }
        )
        training = self.env["product.product"].create(
            {
                "name": "Analytic training",
                "type": "service",
                "purchase_ok": True,
            }
        )
        document = self._inbox(
            "1" * 50,
            self.partner,
            "91013",
            content=_service_nfse_xml("1" * 50),
        )
        development_line = self._purchase_line(development, price=8.0)
        development_line["product_qty"] = 2.0
        order = self._purchase_order(
            self.partner,
            [development_line, self._purchase_line(training, price=4.0)],
        )
        lines = order.order_line.sorted(key=lambda line: (line.sequence, line.id))
        first_analytic = self._analytic_account("Fill development")
        second_analytic = self._analytic_account("Fill training")
        lines[0].analytic_distribution = {str(first_analytic.id): 100}
        lines[1].analytic_distribution = {str(second_analytic.id): 100}
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        wizard.action_confirm()
        kept = order.order_line.sorted(key=lambda line: (line.sequence, line.id))
        self.assertEqual(kept, lines)
        self.assertEqual(kept[0].analytic_distribution, {str(first_analytic.id): 100})
        self.assertEqual(kept[1].analytic_distribution, {str(second_analytic.id): 100})
        self.assertEqual(kept.mapped("product_id"), development | training)

    def test_import_splits_one_service_across_matching_order_lines(self):
        supplier = self._supplier()
        development = self.env["product.product"].create(
            {
                "name": "Development allocation",
                "purchase_ok": True,
                "type": "service",
            }
        )
        training = self.env["product.product"].create(
            {
                "name": "Training allocation",
                "purchase_ok": True,
                "type": "service",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92081")
        document = self._inbox(key, supplier, "92081")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92081",
            [
                {
                    "product_id": development.id,
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 10000.0,
                }
            ],
        )
        fiscal.fiscal_line_ids.issqn_value = 200.0
        fiscal.fiscal_line_ids.issqn_base = 10000.0
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(development, price=8000.0),
                self._purchase_line(training, price=2000.0),
            ],
            confirm=True,
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        ).sorted(key=lambda line: line.purchase_line_id.id)
        self.assertEqual(len(bill_lines), 2)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 2)
        self.assertEqual(bill_lines.mapped("product_id"), development | training)
        self.assertEqual(bill_lines.mapped("purchase_line_id"), order.order_line)
        self.assertEqual(bill_lines[0].price_unit, 8000.0)
        self.assertEqual(bill_lines[1].price_unit, 2000.0)
        self.assertAlmostEqual(
            sum(bill.fiscal_document_id.fiscal_line_ids.mapped("issqn_value")),
            200.0,
        )
        self.assertAlmostEqual(bill_lines[0].fiscal_document_line_id.issqn_value, 160.0)
        self.assertAlmostEqual(bill_lines[1].fiscal_document_line_id.issqn_value, 40.0)
        self.assertFalse(order.dfe_line_warning)
        accounts = bill_lines.mapped("account_id")
        if development.property_account_expense_id and (
            training.property_account_expense_id
        ):
            self.assertEqual(
                bill_lines[0].account_id, development.property_account_expense_id
            )
            self.assertEqual(
                bill_lines[1].account_id, training.property_account_expense_id
            )
        self.assertTrue(accounts)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_import_after_fill_keeps_each_service_product(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        if not hasattr(import_wizard, "_nfse_tax_vals"):
            self.skipTest("national NFS-e import is not installed")
        issuer = self.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", ISSUER_CNPJ)],
            limit=1,
        )
        if not issuer:
            issuer = self.env["res.partner"].create(
                {
                    "name": "NFS-e issuer",
                    "vat": "31.282.204/0001-96",
                    "country_id": self.env.ref("base.br").id,
                    "is_company": True,
                }
            )
        default_service = self.env["product.product"].create(
            {
                "name": "Company default service",
                "type": "service",
                "purchase_ok": True,
            }
        )
        if "nfse_import_product_id" in self.company._fields:
            self.company.nfse_import_product_id = default_service
        development = self.env["product.product"].create(
            {
                "name": "Development after fill",
                "type": "service",
                "purchase_ok": True,
            }
        )
        training = self.env["product.product"].create(
            {
                "name": "Training after fill",
                "type": "service",
                "purchase_ok": True,
            }
        )
        document = self._inbox(
            "4" * 50,
            issuer,
            "91010",
            content=_service_nfse_xml("4" * 50),
        )
        development_line = self._purchase_line(development, price=8.0)
        development_line["product_qty"] = 2.0
        order = self._purchase_order(
            issuer,
            [development_line, self._purchase_line(training, price=4.0)],
        )
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        wizard.action_confirm()
        order.button_confirm()
        order.action_import_dfe_bill(document)
        bill = order.invoice_ids.filtered(lambda move: move.state == "draft")
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        ).sorted(key=lambda line: line.purchase_line_id.id)
        fiscal_lines = bill.fiscal_document_id.fiscal_line_ids.sorted(
            key=lambda line: line.partner_order_line or ""
        )
        self.assertEqual(bill.partner_id, issuer)
        self.assertEqual(len(bill_lines), 2)
        self.assertEqual(bill_lines.mapped("product_id"), development | training)
        self.assertEqual(
            bill_lines.mapped("fiscal_document_line_id.product_id"),
            development | training,
        )
        self.assertEqual(fiscal_lines.mapped("partner_order"), [order.name, order.name])
        self.assertEqual(fiscal_lines.mapped("partner_order_line"), ["1", "2"])
        self.assertEqual(bill_lines[0].quantity, 2.0)
        self.assertEqual(bill_lines[0].price_unit, 8.0)
        self.assertEqual(bill_lines[1].quantity, 1.0)
        self.assertEqual(bill_lines[1].price_unit, 4.0)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_import_after_fill_splits_qty_one_service_lines(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        if not hasattr(import_wizard, "_nfse_tax_vals"):
            self.skipTest("national NFS-e import is not installed")
        issuer = self.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", ISSUER_CNPJ)],
            limit=1,
        )
        if not issuer:
            issuer = self.env["res.partner"].create(
                {
                    "name": "NFS-e issuer",
                    "vat": "31.282.204/0001-96",
                    "country_id": self.env.ref("base.br").id,
                    "is_company": True,
                }
            )
        default_service = self.env["product.product"].create(
            {
                "name": "Company default service qty one",
                "type": "service",
                "purchase_ok": True,
            }
        )
        if "nfse_import_product_id" in self.company._fields:
            self.company.nfse_import_product_id = default_service
        development = self.env["product.product"].create(
            {
                "name": "Development qty one",
                "type": "service",
                "purchase_ok": True,
            }
        )
        training = self.env["product.product"].create(
            {
                "name": "Training qty one",
                "type": "service",
                "purchase_ok": True,
            }
        )
        document = self._inbox(
            "3" * 50,
            issuer,
            "91011",
            content=_service_nfse_xml("3" * 50),
        )
        order = self._purchase_order(
            issuer,
            [
                self._purchase_line(development, price=16.0),
                self._purchase_line(training, price=4.0),
            ],
        )
        order.button_confirm()
        order.button_cancel()
        order.button_draft()
        order.action_link_dfe(document)
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        wizard.action_confirm()
        order.button_confirm()
        order.action_import_dfe_bill(document)
        bill = order.invoice_ids.filtered(lambda move: move.state == "draft")
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        ).sorted(key=lambda line: line.purchase_line_id.id)
        fiscal_lines = bill.fiscal_document_id.fiscal_line_ids.sorted(
            key=lambda line: line.partner_order_line or ""
        )
        self.assertEqual(len(bill_lines), 2)
        self.assertEqual(bill_lines.mapped("product_id"), development | training)
        self.assertEqual(bill_lines.mapped("purchase_line_id"), order.order_line)
        self.assertEqual(fiscal_lines.mapped("partner_order"), [order.name, order.name])
        self.assertEqual(fiscal_lines.mapped("partner_order_line"), ["1", "2"])
        self.assertEqual(bill_lines[0].quantity, 1.0)
        self.assertEqual(bill_lines[0].price_unit, 16.0)
        self.assertEqual(bill_lines[1].quantity, 1.0)
        self.assertEqual(bill_lines[1].price_unit, 4.0)
        self.assertFalse(order.dfe_line_warning)

    def test_import_does_not_split_when_the_service_total_differs(self):
        supplier = self._supplier()
        development = self.env["product.product"].create(
            {
                "name": "Development mismatch",
                "purchase_ok": True,
                "type": "service",
            }
        )
        training = self.env["product.product"].create(
            {
                "name": "Training mismatch",
                "purchase_ok": True,
                "type": "service",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92082")
        document = self._inbox(key, supplier, "92082")
        self._fiscal_document(
            key,
            supplier,
            "92082",
            [
                {
                    "product_id": development.id,
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 10000.0,
                }
            ],
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(development, price=8000.0),
                self._purchase_line(training, price=1500.0),
            ],
            confirm=True,
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        self.assertEqual(len(bill_lines), 1)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 1)
        self.assertEqual(bill_lines.price_unit, 10000.0)
        self.assertEqual(bill_lines.purchase_line_id.product_id, development)
        self.assertFalse(order.dfe_line_warning)

    def test_import_does_not_split_goods_when_the_quantity_differs(self):
        supplier = self._supplier()
        other = self.env["product.product"].create(
            {
                "name": "Other goods allocation",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92083")
        document = self._inbox(key, supplier, "92083")
        self._fiscal_document(
            key,
            supplier,
            "92083",
            [
                {
                    "product_id": self.product.id,
                    "name": "Goods",
                    "quantity": 1.0,
                    "price_unit": 160.0,
                }
            ],
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, price=80.0),
                self._purchase_line(other, price=80.0),
            ],
            confirm=True,
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        self.assertEqual(len(bill_lines), 1)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 1)
        self.assertEqual(bill_lines.price_unit, 160.0)

    def test_import_splits_one_goods_line_across_matching_order_lines(self):
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods allocation",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        wireless = self.env["product.product"].create(
            {
                "name": "Wireless goods allocation",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        gamer = self.env["product.product"].create(
            {
                "name": "Gamer goods allocation",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92093")
        document = self._inbox(key, supplier, "92093")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92093",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 4.0,
                    "price_unit": 50.0,
                }
            ],
        )
        fiscal.fiscal_line_ids.icms_value = 36.0
        wireless_line = self._purchase_line(wireless, price=50.0)
        wireless_line["product_qty"] = 2.0
        gamer_line = self._purchase_line(gamer, price=50.0)
        gamer_line["product_qty"] = 2.0
        order = self._purchase_order(
            supplier,
            [wireless_line, gamer_line],
            confirm=True,
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        ).sorted(key=lambda line: line.purchase_line_id.id)
        self.assertEqual(len(bill_lines), 2)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 2)
        self.assertEqual(bill_lines.mapped("product_id"), wireless | gamer)
        self.assertEqual(bill_lines.mapped("purchase_line_id"), order.order_line)
        self.assertEqual(bill_lines.mapped("quantity"), [2.0, 2.0])
        self.assertEqual(bill_lines.mapped("price_unit"), [50.0, 50.0])
        self.assertAlmostEqual(
            sum(bill.fiscal_document_id.fiscal_line_ids.mapped("icms_value")),
            36.0,
        )
        self.assertFalse(order.dfe_line_warning)

    def test_import_does_not_split_goods_when_the_total_differs(self):
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods mismatch",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        wireless = self.env["product.product"].create(
            {
                "name": "Wireless goods mismatch",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        gamer = self.env["product.product"].create(
            {
                "name": "Gamer goods mismatch",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92094")
        document = self._inbox(key, supplier, "92094")
        self._fiscal_document(
            key,
            supplier,
            "92094",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 4.0,
                    "price_unit": 50.0,
                }
            ],
        )
        wireless_line = self._purchase_line(wireless, price=50.0)
        wireless_line["product_qty"] = 2.0
        gamer_line = self._purchase_line(gamer, price=40.0)
        gamer_line["product_qty"] = 2.0
        order = self._purchase_order(
            supplier,
            [wireless_line, gamer_line],
            confirm=True,
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        self.assertEqual(len(bill_lines), 1)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 1)
        self.assertEqual(bill_lines.product_id, optical)
        self.assertFalse(bill_lines.purchase_line_id)
        self.assertTrue(order.dfe_line_warning)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_keeps_matching_goods_lines(self):
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods fill",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        wireless = self.env["product.product"].create(
            {
                "name": "Wireless goods fill",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        gamer = self.env["product.product"].create(
            {
                "name": "Gamer goods fill",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92095")
        document = self._inbox(key, supplier, "92095")
        self._fiscal_document(
            key,
            supplier,
            "92095",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 4.0,
                    "price_unit": 50.0,
                }
            ],
        )
        wireless_line = self._purchase_line(wireless, price=50.0)
        wireless_line["product_qty"] = 2.0
        gamer_line = self._purchase_line(gamer, price=50.0)
        gamer_line["product_qty"] = 2.0
        order = self._purchase_order(supplier, [wireless_line, gamer_line])
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        lines = wizard.line_ids.sorted(key=lambda line: line.purchase_line_id.id)
        self.assertEqual(len(lines), 2)
        self.assertEqual(lines.mapped("product_id"), wireless | gamer)
        self.assertEqual(lines.mapped("quantity"), [2.0, 2.0])
        wizard.action_confirm()
        kept = order.order_line.sorted(key=lambda line: (line.sequence, line.id))
        self.assertEqual(len(kept), 2)
        self.assertEqual(kept.mapped("product_id"), wireless | gamer)
        self.assertEqual(kept.mapped("product_qty"), [2.0, 2.0])
        self.assertFalse(order.invoice_ids)

    def _goods_group_order(self, supplier, product, count=4, price=50.0):
        lines = []
        for _index in range(count):
            line = self._purchase_line(product, price=price)
            line["product_qty"] = 1.0
            lines.append(line)
        return self._purchase_order(supplier, lines, confirm=True)

    def test_import_splits_matching_goods_groups(self):
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods group",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92096")
        document = self._inbox(key, supplier, "92096")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92096",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 2.0,
                    "price_unit": 50.0,
                },
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 2.0,
                    "price_unit": 50.0,
                },
            ],
        )
        fiscal.fiscal_line_ids[0].icms_value = 18.0
        fiscal.fiscal_line_ids[1].icms_value = 18.0
        order = self._goods_group_order(supplier, optical)
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        ).sorted(key=lambda line: line.purchase_line_id.id)
        self.assertEqual(len(bill_lines), 4)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 4)
        self.assertEqual(set(bill_lines.mapped("product_id")), {optical})
        self.assertEqual(bill_lines.mapped("purchase_line_id"), order.order_line)
        self.assertEqual(bill_lines.mapped("quantity"), [1.0, 1.0, 1.0, 1.0])
        self.assertEqual(bill_lines.mapped("price_unit"), [50.0, 50.0, 50.0, 50.0])
        self.assertAlmostEqual(
            sum(bill.fiscal_document_id.fiscal_line_ids.mapped("icms_value")),
            36.0,
        )
        self.assertFalse(order.dfe_line_warning)

    def test_import_does_not_split_goods_groups_when_the_quantity_differs(self):
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods group mismatch",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92097")
        document = self._inbox(key, supplier, "92097")
        self._fiscal_document(
            key,
            supplier,
            "92097",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 1.0,
                    "price_unit": 50.0,
                },
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 1.0,
                    "price_unit": 50.0,
                },
            ],
        )
        order = self._goods_group_order(supplier, optical)
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        self.assertEqual(len(bill_lines), 2)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 2)
        self.assertFalse(bill_lines.purchase_line_id)
        self.assertTrue(order.dfe_line_warning)

    def test_import_does_not_split_goods_groups_when_a_line_spans_xml_lines(self):
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods group span",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92098")
        document = self._inbox(key, supplier, "92098")
        self._fiscal_document(
            key,
            supplier,
            "92098",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 3.0,
                    "price_unit": 50.0,
                },
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 1.0,
                    "price_unit": 50.0,
                },
            ],
        )
        first = self._purchase_line(optical, price=50.0)
        first["product_qty"] = 2.0
        second = self._purchase_line(optical, price=50.0)
        second["product_qty"] = 2.0
        order = self._purchase_order(supplier, [first, second], confirm=True)
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        self.assertEqual(len(bill_lines), 2)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 2)
        self.assertFalse(bill_lines.purchase_line_id)
        self.assertTrue(order.dfe_line_warning)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_keeps_matching_goods_groups(self):
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods group fill",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92099")
        document = self._inbox(key, supplier, "92099")
        self._fiscal_document(
            key,
            supplier,
            "92099",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 2.0,
                    "price_unit": 50.0,
                },
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 2.0,
                    "price_unit": 50.0,
                },
            ],
        )
        lines = []
        for _index in range(4):
            line = self._purchase_line(optical, price=50.0)
            line["product_qty"] = 1.0
            lines.append(line)
        order = self._purchase_order(supplier, lines)
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        lines = wizard.line_ids.sorted(key=lambda line: line.purchase_line_id.id)
        self.assertEqual(len(lines), 4)
        self.assertEqual(set(lines.mapped("product_id")), {optical})
        self.assertEqual(lines.mapped("quantity"), [1.0, 1.0, 1.0, 1.0])
        wizard.action_confirm()
        kept = order.order_line.sorted(key=lambda line: (line.sequence, line.id))
        self.assertEqual(len(kept), 4)
        self.assertEqual(set(kept.mapped("product_id")), {optical})
        self.assertEqual(kept.mapped("product_qty"), [1.0, 1.0, 1.0, 1.0])
        self.assertFalse(order.invoice_ids)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_writes_the_note_taxes_on_matching_goods_groups(self):
        icms = self.env.ref("l10n_br_fiscal.tax_icms_18", raise_if_not_found=False)
        pis = self.env.ref("l10n_br_fiscal.tax_pis_0_65", raise_if_not_found=False)
        if not icms or not pis:
            self.skipTest("fiscal tax data is not installed")
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods group tax",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92100")
        document = self._inbox(key, supplier, "92100")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92100",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 2.0,
                    "price_unit": 50.0,
                },
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 2.0,
                    "price_unit": 50.0,
                },
            ],
        )
        fiscal.fiscal_line_ids.write({"fiscal_tax_ids": [Command.set(icms.ids)]})
        lines = []
        for _index in range(4):
            line = self._purchase_line(optical, price=50.0)
            line["product_qty"] = 1.0
            lines.append(line)
        order = self._purchase_order(supplier, lines)
        order.order_line.write({"fiscal_tax_ids": [Command.set(pis.ids)]})
        action = order.action_fill_dfe(document)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(action["res_id"])
        wizard.action_confirm()
        kept = order.order_line.sorted(key=lambda line: (line.sequence, line.id))
        self.assertEqual(len(kept), 4)
        for line in kept:
            self.assertEqual(line.fiscal_tax_ids, icms)
        self.assertFalse(order.invoice_ids)

    def test_the_unique_banner_opens_the_preselected_pdf(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92012"),
            supplier,
            "92012",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        self.assertEqual(order.dfe_preselected_id, document)
        with patch.object(
            type(document),
            "make_pdf",
            return_value={
                "type": "ir.actions.act_url",
                "url": "/web/content/1?download=true",
            },
        ):
            action = order.action_pdf_preselected_dfe_bill()
        self.assertEqual(action["url"], "/web/content/1?download=false")
        self.assertEqual(action["target"], "new")
        self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92013"),
            supplier,
            "92013",
        )
        order.invalidate_recordset(["dfe_candidate_ids", "dfe_preselected_id"])
        self.assertFalse(order.dfe_preselected_id)
        with self.assertRaisesRegex(
            UserError, "Choose a DF-e document to open the PDF"
        ):
            order.with_context(lang="en_US").action_pdf_preselected_dfe_bill()

    def test_a_posted_or_cancelled_document_is_not_eligible(self):
        supplier = self._supplier()
        cancelled = self._inbox(
            "352001595943150001575500100000009120000051",
            supplier,
            "92051",
            state="3",
        )
        posted_key = _nfe_access_key(SUPPLIER_CNPJ, "92052")
        posted = self._inbox(posted_key, supplier, "92052")
        fiscal = self._fiscal_document(
            posted_key,
            supplier,
            "92052",
            [
                {
                    "product_id": self.product.id,
                    "name": "Posted service",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        move = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
                "fiscal_document_id": fiscal.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Posted service",
                            "quantity": 1.0,
                            "price_unit": 80.0,
                        }
                    )
                ],
            }
        )
        self.env.cr.execute(
            "UPDATE account_move SET state = 'posted' WHERE id = %s", (move.id,)
        )
        move.invalidate_recordset()
        order = self._purchase_order(
            supplier, [self._purchase_line(self.product)], confirm=True
        )
        self.assertIn(cancelled, order.dfe_candidate_ids)
        self.assertIn(posted, order.dfe_candidate_ids)
        self.assertTrue(cancelled.dfe_bill_block_reason)
        self.assertTrue(posted.dfe_bill_block_reason)
        self.assertFalse(order.dfe_preselected_id)
        with self.assertRaises(UserError):
            order.action_import_dfe_bill(cancelled)
        with self.assertRaises(UserError):
            order.action_import_dfe_bill(posted)
        self.assertFalse(order.dfe_document_id)

    def test_import_links_the_unique_product_and_does_not_duplicate_the_bill(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "92021")
        document = self._inbox(key, supplier, "92021")
        self._fiscal_document(
            key,
            supplier,
            "92021",
            [
                {
                    "product_id": self.product.id,
                    "name": "Imported service",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(self.product)], confirm=True
        )
        order.action_import_dfe_bill(document)
        self.assertEqual(order.dfe_document_id, document)
        bill = self.env["account.move"].search(
            [
                ("fiscal_document_id.document_key", "=", key),
                ("state", "!=", "cancel"),
            ]
        )
        self.assertEqual(len(bill), 1)
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertFalse(order.dfe_line_warning)
        order.invalidate_recordset(["dfe_candidate_ids", "dfe_preselected_id"])
        self.assertFalse(
            document.with_context(dfe_purchase_order_id=order.id).dfe_bill_block_reason
        )
        other = self._purchase_order(supplier, [self._purchase_line(self.product)])
        self.assertIn(document, other.dfe_candidate_ids)
        self.assertTrue(document.dfe_bill_block_reason)
        self.assertNotEqual(other.dfe_preselected_id, document)
        order.action_import_dfe_bill(document)
        self.assertEqual(
            self.env["account.move"].search_count(
                [
                    ("fiscal_document_id.document_key", "=", key),
                    ("state", "!=", "cancel"),
                ]
            ),
            1,
        )

    def test_an_ambiguous_product_stays_unlinked(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "92031")
        document = self._inbox(key, supplier, "92031")
        self._fiscal_document(
            key,
            supplier,
            "92031",
            [
                {
                    "product_id": self.product.id,
                    "name": "First",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                },
                {
                    "product_id": self.product.id,
                    "name": "Second",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                },
            ],
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, price=80.0),
                self._purchase_line(self.product, price=90.0),
            ],
            confirm=True,
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        self.assertFalse(bill.invoice_line_ids.purchase_line_id)
        self.assertTrue(order.dfe_line_warning)

    def test_a_line_filled_from_one_note_is_not_billed_by_another(self):
        supplier = self._supplier()
        first_key = _nfe_access_key(SUPPLIER_CNPJ, "92120")
        second_key = _nfe_access_key(SUPPLIER_CNPJ, "92121")
        first = self._inbox(first_key, supplier, "92120")
        second = self._inbox(second_key, supplier, "92121")
        self._fiscal_document(
            first_key,
            supplier,
            "92120",
            [
                {
                    "product_id": self.product.id,
                    "name": "PRODUTO MOCK",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        self._fiscal_document(
            second_key,
            supplier,
            "92121",
            [
                {
                    "product_id": self.product.id,
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(self.product, price=80.0)]
        )
        order.dfe_document_ids = first | second
        order.order_line.write(
            {
                "dfe_document_id": second.id,
                "partner_order": order.name,
                "partner_order_line": "1",
            }
        )
        order.button_confirm()
        order.action_import_dfe_bill(first)
        first_bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", first_key)], limit=1
        )
        self.assertFalse(first_bill.invoice_line_ids.purchase_line_id)
        self.assertFalse(order.order_line.qty_invoiced)
        self.assertIn("PRODUTO MOCK", order.dfe_line_warning)
        order.action_import_dfe_bill(second)
        second_bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", second_key)], limit=1
        )
        self.assertEqual(
            second_bill.invoice_line_ids.purchase_line_id, order.order_line
        )
        self.assertIn("PRODUTO MOCK", order.dfe_line_warning)
        self.assertNotIn("SERVICO MOCK", order.dfe_line_warning)

    def test_xped_links_only_the_referenced_line(self):
        supplier = self._supplier()
        other = self.env["product.product"].create(
            {
                "name": "Other inbox item",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92041")
        document = self._inbox(key, supplier, "92041")
        self._fiscal_document(
            key,
            supplier,
            "92041",
            [
                {
                    "product_id": self.product.id,
                    "name": "Referenced",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                    "partner_order": "PO-41",
                    "partner_order_line": "2",
                }
            ],
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, xped="PO-41", item="1"),
                self._purchase_line(other, price=50.0, xped="PO-41", item="2"),
            ],
            confirm=True,
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        referenced = order.order_line.filtered(
            lambda line: line.partner_order_line == "2"
        )
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, referenced)
        self.assertFalse(order.dfe_line_warning)

    def test_a_zero_padded_nitemped_matches_the_purchase_line(self):
        supplier = self._supplier()
        order = self._purchase_order(
            supplier,
            [self._purchase_line(self.product, xped="PO-PAD", item="1")],
        )
        line = order.order_line
        self.assertEqual(order._xped_purchase_lines("PO-PAD", "001"), line)
        self.assertFalse(order._xped_purchase_lines("PO-PAD", "A"))
        line.partner_order_line = "A"
        self.assertEqual(order._xped_purchase_lines("PO-PAD", "A"), line)
        self.assertFalse(order._xped_purchase_lines("PO-PAD", "001"))

    def test_a_service_line_without_a_product_uses_the_purchase_line(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "92061")
        document = self._inbox(key, supplier, "92061")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92061",
            [
                {
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        fiscal.fiscal_line_ids.write(
            {
                "product_id": False,
                "uom_id": False,
                "name": "SERVICO MOCK",
                "price_unit": 80.0,
            }
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(self.product, price=10.0)], confirm=True
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        self.assertEqual(bill.invoice_line_ids.product_id, self.product)
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertEqual(bill.invoice_line_ids.price_unit, 80.0)
        self.assertEqual(bill.invoice_line_ids.name, "SERVICO MOCK")
        self.assertEqual(fiscal.fiscal_line_ids.name, "SERVICO MOCK")

    def test_a_unique_purchase_line_replaces_the_default_dfe_product(self):
        supplier = self._supplier()
        chosen = self.env["product.product"].create(
            {
                "name": "Chosen service",
                "purchase_ok": True,
                "type": "service",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92063")
        document = self._inbox(key, supplier, "92063")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92063",
            [
                {
                    "product_id": self.product.id,
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(chosen, price=10.0)], confirm=True
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        self.assertEqual(fiscal.fiscal_line_ids.product_id, chosen)
        self.assertEqual(bill.invoice_line_ids.product_id, chosen)
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertEqual(bill.invoice_line_ids.price_unit, 80.0)
        self.assertEqual(bill.invoice_line_ids.name, "SERVICO MOCK")
        self.assertFalse(order.dfe_line_warning)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_generated_lines_keep_the_dfe_item_when_the_product_changes(self):
        supplier = self._supplier()
        first = self.env["product.product"].create(
            {
                "name": "Generated item one",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        second = self.env["product.product"].create(
            {
                "name": "Generated item two",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        chosen = self.env["product.product"].create(
            {
                "name": "Buyer chosen item two",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92067")
        document = self._inbox(key, supplier, "92067")
        self._fiscal_document(
            key,
            supplier,
            "92067",
            [
                {
                    "product_id": first.id,
                    "name": "XML item one",
                    "quantity": 1.0,
                    "price_unit": 10.0,
                },
                {
                    "product_id": second.id,
                    "name": "XML item two",
                    "quantity": 2.0,
                    "price_unit": 20.0,
                },
            ],
        )
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": document.id,
                "partner_id": supplier.id,
                "fiscal_operation_id": False,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": first.id,
                            "name": "XML item one",
                            "quantity": 1.0,
                            "uom_id": first.uom_po_id.id,
                            "price_unit": 10.0,
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "product_id": second.id,
                            "name": "XML item two",
                            "quantity": 2.0,
                            "uom_id": second.uom_po_id.id,
                            "price_unit": 20.0,
                        },
                    ),
                ],
            }
        )
        action = wizard.action_confirm()
        order = self.env["purchase.order"].browse(action["res_id"])
        lines = order.order_line.sorted(key=lambda line: (line.sequence, line.id))
        self.assertEqual(lines.mapped("partner_order"), [order.name, order.name])
        self.assertEqual(lines.mapped("partner_order_line"), ["1", "2"])
        lines[1].product_id = chosen
        order.button_confirm()
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        ).sorted(key=lambda line: line.id)
        self.assertEqual(bill_lines[0].product_id, first)
        self.assertEqual(bill_lines[1].product_id, chosen)
        self.assertEqual(bill_lines[0].purchase_line_id, lines[0])
        self.assertEqual(bill_lines[1].purchase_line_id, lines[1])
        self.assertEqual(bill_lines[1].name, "XML item two")
        self.assertEqual(bill_lines[1].price_unit, 20.0)
        self.assertFalse(order.dfe_line_warning)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_a_removed_generated_line_is_not_guessed_on_import(self):
        supplier = self._supplier()
        first = self.env["product.product"].create(
            {
                "name": "Kept generated item",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        second = self.env["product.product"].create(
            {
                "name": "Removed generated item",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92068")
        document = self._inbox(key, supplier, "92068")
        self._fiscal_document(
            key,
            supplier,
            "92068",
            [
                {
                    "product_id": first.id,
                    "name": "XML kept",
                    "quantity": 1.0,
                    "price_unit": 10.0,
                },
                {
                    "product_id": second.id,
                    "name": "XML removed",
                    "quantity": 1.0,
                    "price_unit": 20.0,
                },
            ],
        )
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": document.id,
                "partner_id": supplier.id,
                "fiscal_operation_id": False,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": first.id,
                            "name": "XML kept",
                            "quantity": 1.0,
                            "uom_id": first.uom_po_id.id,
                            "price_unit": 10.0,
                        },
                    ),
                    (
                        0,
                        0,
                        {
                            "product_id": second.id,
                            "name": "XML removed",
                            "quantity": 1.0,
                            "uom_id": second.uom_po_id.id,
                            "price_unit": 20.0,
                        },
                    ),
                ],
            }
        )
        order = self.env["purchase.order"].browse(wizard.action_confirm()["res_id"])
        lines = order.order_line.sorted(key=lambda line: (line.sequence, line.id))
        lines[1].unlink()
        order.button_confirm()
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        linked = bill_lines.filtered("purchase_line_id")
        self.assertEqual(linked.purchase_line_id, order.order_line)
        self.assertEqual(len(bill_lines), 2)

    def test_reimport_updates_the_draft_bill_product_from_the_order(self):
        supplier = self._supplier()
        chosen = self.env["product.product"].create(
            {
                "name": "Chosen service again",
                "purchase_ok": True,
                "type": "service",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92064")
        document = self._inbox(key, supplier, "92064")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92064",
            [
                {
                    "product_id": self.product.id,
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
                "fiscal_document_id": fiscal.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "SERVICO MOCK",
                            "quantity": 1.0,
                            "price_unit": 80.0,
                            "fiscal_document_line_id": fiscal.fiscal_line_ids.id,
                        }
                    )
                ],
            }
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(chosen, price=10.0)], confirm=True
        )
        order.action_import_dfe_bill(document)
        self.assertEqual(bill.invoice_line_ids.product_id, chosen)
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertEqual(bill.invoice_line_ids.name, "SERVICO MOCK")
        self.assertEqual(
            self.env["account.move"].search_count(
                [
                    ("fiscal_document_id.document_key", "=", key),
                    ("state", "!=", "cancel"),
                ]
            ),
            1,
        )

    def test_two_purchase_lines_keep_the_imported_dfe_product(self):
        supplier = self._supplier()
        chosen = self.env["product.product"].create(
            {
                "name": "Other chosen service",
                "purchase_ok": True,
                "type": "service",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92065")
        document = self._inbox(key, supplier, "92065")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92065",
            [
                {
                    "product_id": self.product.id,
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(chosen, price=10.0),
                self._purchase_line(chosen, price=20.0),
            ],
            confirm=True,
        )
        order.action_import_dfe_bill(document)
        bill = self.env["account.move"].search(
            [("fiscal_document_id.document_key", "=", key)], limit=1
        )
        self.assertEqual(fiscal.fiscal_line_ids.product_id, self.product)
        self.assertEqual(bill.invoice_line_ids.product_id, self.product)
        self.assertFalse(bill.invoice_line_ids.purchase_line_id)
        self.assertTrue(order.dfe_line_warning)

    def test_the_bill_hook_uses_the_unique_purchase_product(self):
        supplier = self._hook_partner()
        chosen = self.env["product.product"].create(
            {
                "name": "Hook chosen service",
                "purchase_ok": True,
                "type": "service",
            }
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "92066")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92066",
            [
                {
                    "product_id": self.product.id,
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
                "fiscal_document_id": fiscal.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "SERVICO MOCK",
                            "quantity": 1.0,
                            "price_unit": 80.0,
                            "fiscal_document_line_id": fiscal.fiscal_line_ids.id,
                        }
                    )
                ],
            }
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(chosen, price=10.0)], confirm=True
        )
        self._hook_wizard()._link_purchase_order_lines(bill, fiscal)
        self.assertEqual(bill.invoice_line_ids.product_id, chosen)
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertEqual(bill.invoice_line_ids.name, "SERVICO MOCK")

    def test_a_service_line_without_a_product_stays_unmapped_when_ambiguous(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "92062")
        document = self._inbox(key, supplier, "92062")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "92062",
            [
                {
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        fiscal.fiscal_line_ids.write({"product_id": False, "uom_id": False})
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, price=10.0),
                self._purchase_line(self.product, price=20.0),
            ],
            confirm=True,
        )
        with self.assertRaises(UserError):
            order.action_import_dfe_bill(document)
        self.assertFalse(order.dfe_document_id)

    def test_denied_and_unauthorized_documents_stay_blocked(self):
        supplier = self._supplier()
        denied = self._inbox(
            "352001595943150001575500100000009300000001",
            supplier,
            "93001",
            state="2",
        )
        other = self._inbox(
            "352001595943150001575500100000009300000002",
            supplier,
            "93002",
            state="9",
        )
        incomplete = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": "352001595943150001575500100000009300000003",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "document_number": "93003",
                "partner_id": supplier.id,
            }
        )
        blank = self._inbox(
            "352001595943150001575500100000009300000004",
            supplier,
            "93004",
        )
        blank.document_state = False
        for document, snippet in (
            (denied, "denied"),
            (other, "authorized"),
        ):
            purchase_reason = document.with_context(lang="en_US").purchase_block_reason
            bill_reason = document.with_context(lang="en_US").dfe_bill_block_reason
            self.assertIn(snippet, purchase_reason)
            self.assertIn(snippet, bill_reason)
        self.assertIn(
            "authorized",
            blank.with_context(lang="en_US").purchase_block_reason,
        )
        self.assertFalse(blank.dfe_bill_block_reason)
        self.assertIn(
            "completed",
            incomplete.with_context(lang="en_US").dfe_bill_block_reason,
        )
        self.assertFalse(incomplete.purchase_block_reason)
        with self.assertRaisesRegex(UserError, "DF-e is completed"):
            incomplete.with_context(lang="en_US").action_generate_purchase_order()
        self.assertIn(
            "denied",
            denied.with_context(lang="en_US")._get_dfe_bill_block_reason() or "",
        )
        blocked = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "document_key": denied.access_key,
            }
        )
        with self.assertRaisesRegex(UserError, "denied"):
            blocked.with_context(lang="en_US").action_import_purchase_order()

    def test_the_monitor_shows_the_purchase_block_reason(self):
        document = self.env["l10n_br_fiscal_dfe.document"]
        form = document.get_view(view_type="form")
        self.assertIn("purchase_block_reason", form["arch"])
        self.assertIn("alert-warning", form["arch"])
        for xmlid in (
            "l10n_br_fiscal_dfe.l10n_br_fiscal_dfe_document_tree",
            "l10n_br_nfe_dfe.nfe_dfe_document_tree",
            "l10n_br_nfse_dfe.nfse_dfe_document_tree",
        ):
            view = self.env.ref(xmlid, raise_if_not_found=False)
            if not view:
                continue
            listed = document.get_view(view.id, view_type="list")
            self.assertIn("purchase_block_reason", listed["arch"])
        candidates = self.env.ref(
            "l10n_br_purchase_dfe.l10n_br_fiscal_dfe_document_purchase_candidate_list"
        )
        candidate_arch = document.get_view(candidates.id, view_type="list")["arch"]
        self.assertIn("dfe_bill_block_reason", candidate_arch)
        self.assertIn('name="serie"', candidate_arch)
        self.assertIn('name="action_preview_pdf_for_purchase"', candidate_arch)
        self.assertIn("dfe_candidate_reason", candidate_arch)
        self.assertIn("Import DF-e", candidate_arch)
        self.assertIn("Link DF-e", candidate_arch)
        self.assertIn("Fill from DF-e", candidate_arch)
        self.assertIn('name="dfe_filled"', candidate_arch)
        self.assertIn('name="dfe_filled_label"', candidate_arch)
        self.assertIn("Filled", candidate_arch)
        self.assertNotIn("purchase_block_reason", candidate_arch)
        form = self.env["purchase.order"].get_view(view_type="form")
        self.assertIn("action_pdf_preselected_dfe_bill", form["arch"])
        self.assertIn("action_link_preselected_dfe", form["arch"])
        self.assertIn("action_fill_preselected_dfe", form["arch"])
        self.assertIn("action_fill_linked_dfe", form["arch"])
        self.assertIn("dfe_show_fill_linked", form["arch"])
        self.assertIn("dfe_banner_filled", form["arch"])
        self.assertIn("btn-primary", form["arch"])
        self.assertIn("action_unlink_dfe", form["arch"])
        self.assertIn("action_import_eligible_dfe_bills", form["arch"])
        self.assertIn("dfe_preselected_serie", form["arch"])
        self.assertIn("dfe_document_display", form["arch"])
        self.assertIn("dfe_access_key", form["arch"])
        self.assertIn('name="dfe_line_warning"', form["arch"])
        self.assertRegex(
            form["arch"],
            r'<field[^>]*name="dfe_line_warning"[^>]*readonly="1"'
            r'|<field[^>]*readonly="1"[^>]*name="dfe_line_warning"',
        )
        wizard_form = self.env["l10n_br_fiscal_dfe.purchase.wizard"].get_view(
            view_type="form"
        )
        self.assertIn("replace_order_lines", wizard_form["arch"])
        self.assertIn(
            "This replaces the current purchase order lines. Continue?",
            wizard_form["arch"],
        )

    def test_a_rejected_manifestation_blocks_the_purchase_order(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "93005"),
            supplier,
            "93005",
        )
        if "manifestation_status" not in document._fields:
            self.skipTest("nfe manifestation is not installed")
        self.env["l10n_br_nfe.md_event"].create(
            {
                "access_key": document.access_key,
                "event_type": "desconhecido",
                "state": "done",
                "company_id": self.company.id,
            }
        )
        document.invalidate_recordset()
        reason = document.with_context(lang="en_US").purchase_block_reason
        bill_reason = document.with_context(lang="en_US").dfe_bill_block_reason
        self.assertIn("rejected", reason)
        self.assertIn("rejected", bill_reason)

    def test_generating_an_order_opens_the_wizard_for_a_complete_document(self):
        supplier = self._supplier()
        document = self._inbox(
            "352001595943150001575500100000009300000006",
            supplier,
            "93006",
        )
        self.assertFalse(document._get_dfe_bill_block_reason())
        other_order = self._purchase_order(
            supplier, [self._purchase_line(self.product)]
        )
        self.assertFalse(document._get_dfe_bill_block_reason(other_order))
        if "nfse_import_product_id" in self.company._fields:
            service = self.env["product.product"].create(
                {
                    "name": "Default NFS-e service",
                    "type": "service",
                    "purchase_ok": True,
                }
            )
            self.company.nfse_import_product_id = service
        action = document.action_generate_purchase_order()
        self.assertEqual(action["res_model"], "l10n_br_fiscal.document.import.wizard")
        self.assertEqual(
            action["context"]["default_company_id"],
            self.company.id,
        )
        if "nfse_import_product_id" in self.company._fields:
            self.assertEqual(
                action["context"]["default_product_id"],
                self.company.nfse_import_product_id.id,
            )

    def _inbox_citing(self, partner, number, *names):
        body = "".join(f"<xPed>{name}</xPed>" for name in names)
        return self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, number),
            partner,
            number,
            content=f"<nfe><det><prod>{body}</prod></det></nfe>".encode(),
        )

    def test_an_xped_links_the_existing_purchase_order(self):
        supplier = self._supplier()
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        document = self._inbox_citing(supplier, "94001", order.name)
        self.assertEqual(document.purchase_link_order_id, order)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": document.id,
                "partner_id": supplier.id,
                "fiscal_operation_id": False,
                "line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product.id,
                            "name": "Linked service",
                            "quantity": 1.0,
                            "price_unit": 80.0,
                        },
                    )
                ],
            }
        )
        action = wizard.action_confirm()
        self.assertEqual(action["res_model"], "purchase.order")
        self.assertEqual(action["res_id"], order.id)
        self.assertEqual(order.dfe_document_id, document)
        self.assertEqual(document.utilization, "linked")
        self.assertEqual(
            self.env["purchase.order"].search_count(
                [("dfe_document_id", "=", document.id)]
            ),
            1,
        )
        again = document.action_generate_purchase_order()
        self.assertEqual(again["res_id"], order.id)

    def test_the_import_links_the_cited_order_before_creating_a_bill(self):
        supplier = self._supplier()
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        document = self._inbox_citing(supplier, "94002", order.name)
        fiscal_before = self.env["l10n_br_fiscal.document"].search_count(
            [("document_key", "=", document.access_key)]
        )
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "document_key": document.access_key,
            }
        )
        action = wizard.action_import_purchase_order()
        self.assertEqual(action["res_id"], order.id)
        self.assertEqual(order.dfe_document_id, document)
        self.assertEqual(
            self.env["l10n_br_fiscal.document"].search_count(
                [("document_key", "=", document.access_key)]
            ),
            fiscal_before,
        )

    def test_several_cited_orders_open_a_choice_and_link_nothing(self):
        supplier = self._supplier()
        first = self._purchase_order(supplier, [self._purchase_line(self.product)])
        second = self._purchase_order(supplier, [self._purchase_line(self.product)])
        document = self._inbox_citing(supplier, "94003", first.name, second.name)
        self.assertFalse(document.purchase_link_order_id)
        action = document.action_generate_purchase_order()
        self.assertEqual(action["res_model"], "purchase.order")
        self.assertEqual(action["view_mode"], "list")
        self.assertEqual(set(action["domain"][0][2]), {first.id, second.id})
        self.assertFalse(first.dfe_document_id)
        self.assertFalse(second.dfe_document_id)
        linked = first.with_context(
            link_dfe_document_id=document.id
        ).action_link_dfe_document()
        self.assertEqual(linked["res_id"], first.id)
        self.assertEqual(first.dfe_document_id, document)
        self.assertFalse(second.dfe_document_id)

    def test_a_document_without_xped_still_opens_the_import_wizard(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "94004"),
            supplier,
            "94004",
        )
        action = document.action_generate_purchase_order()
        self.assertEqual(action["res_model"], "l10n_br_fiscal.document.import.wizard")
        self.assertFalse(document.purchase_order_id)

    def test_a_cancelled_or_taken_order_is_not_linked_from_xped(self):
        supplier = self._supplier()
        cancelled = self._purchase_order(supplier, [self._purchase_line(self.product)])
        cancelled.button_cancel()
        document = self._inbox_citing(supplier, "94005", cancelled.name)
        action = document.action_generate_purchase_order()
        self.assertEqual(action["res_model"], "l10n_br_fiscal.document.import.wizard")
        self.assertFalse(cancelled.dfe_document_id)

        taken = self._purchase_order(supplier, [self._purchase_line(self.product)])
        other = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "94006"),
            supplier,
            "94006",
        )
        taken.dfe_document_id = other
        cited = self._inbox_citing(supplier, "94007", taken.name)
        action = cited.action_generate_purchase_order()
        self.assertEqual(action["res_id"], taken.id)
        self.assertEqual(taken.dfe_document_ids, other | cited)

    def test_several_open_orders_open_the_list(self):
        supplier = self._supplier()
        document = self._inbox(
            "352001595943150001575500100000009300000007",
            supplier,
            "93007",
        )
        first = self._purchase_order(supplier, [self._purchase_line(self.product)])
        second = self._purchase_order(supplier, [self._purchase_line(self.product)])
        first.dfe_document_id = document
        second.dfe_document_id = document
        action = document.action_generate_purchase_order()
        self.assertEqual(set(action["domain"][0][2]), {first.id, second.id})
        third = self._purchase_order(supplier, [self._purchase_line(self.product)])
        reason = document.with_context(lang="en_US")._get_dfe_bill_block_reason(third)
        self.assertIn("linked", reason)

    def test_the_vendor_bill_action_needs_the_open_purchase_order(self):
        supplier = self._supplier()
        document = self._inbox(
            "352001595943150001575500100000009300000008",
            supplier,
            "93008",
        )
        with self.assertRaisesRegex(UserError, "Open the purchase order"):
            document.with_context(lang="en_US").action_import_vendor_bill_for_purchase()

    def test_the_import_wizard_refuses_an_outgoing_document(self):
        if not self.company.vat:
            self.company.vat = "31.282.204/0001-96"
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "issuer_cnpj": self.company.vat,
                "file": base64.b64encode(b"<nfe/>"),
            }
        )
        self.assertEqual(wizard.fiscal_operation_type, "out")
        with self.assertRaisesRegex(UserError, "incoming document"):
            wizard.with_context(lang="en_US").action_import_purchase_order()

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_the_import_wizard_reads_a_file_that_has_no_key_yet(self):
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "file": base64.b64encode(b"<nfe/>"),
            }
        )
        with self.assertRaises(UserError):
            wizard.action_import_purchase_order()

    def test_the_import_wizard_reopens_the_linked_order(self):
        supplier = self._supplier()
        document = self._inbox(
            "352001595943150001575500100000009300000009",
            supplier,
            "93009",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        order.dfe_document_id = document
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "document_key": document.access_key,
            }
        )
        action = wizard.action_import_purchase_order()
        self.assertEqual(action["res_id"], order.id)
        bare = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": self.company.id}
        )
        self.assertFalse(bare._purchase_inbox())

    def test_a_posted_bill_and_a_line_without_a_product_are_refused(self):
        document_type = self.env.ref(
            "l10n_br_fiscal.document_55", raise_if_not_found=False
        )
        if not document_type:
            self.skipTest("fiscal document data is not installed")
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "93011")
        inbox = self._inbox(key, supplier, "93011")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "93011",
            [
                {
                    "product_id": self.product.id,
                    "name": "Posted service",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        move = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
                "fiscal_document_id": fiscal.id,
                "invoice_origin": "keep",
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Posted service",
                            "quantity": 1.0,
                            "price_unit": 80.0,
                        }
                    )
                ],
            }
        )
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].with_company(
            self.company
        )
        self.env.cr.execute(
            "UPDATE account_move SET state = 'posted' WHERE id = %s", (move.id,)
        )
        move.invalidate_recordset()
        with self.assertRaises(UserError):
            wizard._vendor_bill_for_purchase(fiscal)
        self.assertIn(
            "posted",
            inbox.with_context(lang="en_US").purchase_block_reason,
        )
        move_draft = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "name": "Unmapped",
                            "quantity": 1.0,
                            "price_unit": 5.0,
                        }
                    )
                ],
            }
        )
        with self.assertRaisesRegex(UserError, "Map a product"):
            wizard.with_context(lang="en_US")._create_purchase_order_from_bill(
                move_draft, fiscal, self.env["l10n_br_fiscal_dfe.document"]
            )
        taxes = wizard._dfe_fiscal_taxes(move_draft.invoice_line_ids)
        self.assertFalse(taxes)
        empty_move = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
            }
        )
        with self.assertRaisesRegex(UserError, "Item"):
            wizard.with_context(lang="en_US")._create_purchase_order_from_bill(
                empty_move, fiscal, self.env["l10n_br_fiscal_dfe.document"]
            )

    def test_an_order_without_an_inbox_still_opens_the_purchase_order(self):
        document_type = self.env.ref(
            "l10n_br_fiscal.document_55", raise_if_not_found=False
        )
        if not document_type:
            self.skipTest("fiscal document data is not installed")
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "93012")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "93012",
            [
                {
                    "product_id": self.product.id,
                    "name": "Imported service",
                    "quantity": 1.0,
                    "price_unit": 40.0,
                }
            ],
        )
        emission = fields.Datetime.to_datetime("2026-02-02 10:00:00")
        fiscal.document_date = emission
        move = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
                "fiscal_document_id": fiscal.id,
                "invoice_origin": "already-set",
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Imported service",
                            "quantity": 1.0,
                            "price_unit": 40.0,
                            "fiscal_document_line_id": fiscal.fiscal_line_ids.id,
                        }
                    )
                ],
            }
        )
        self.company.purchase_fiscal_operation_id = False
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "document_key": key,
            }
        )
        action = wizard.action_import_purchase_order()
        order = self.env["purchase.order"].browse(action["res_id"])
        self.assertEqual(order.order_line.product_id, self.product)
        self.assertEqual(order.date_order, emission)
        self.assertEqual(order.order_line.date_planned, emission)
        self.assertEqual(move.invoice_origin, "already-set")
        self.assertEqual(action["view_mode"], "form")
        self.assertEqual(fiscal.fiscal_line_ids.partner_order, order.name)
        self.assertEqual(fiscal.fiscal_line_ids.partner_order_line, "1")

    def test_a_purchase_order_without_a_supplier_has_no_inbox(self):
        empty = self.env["purchase.order"].new({})
        self.assertEqual(empty._supplier_digits(), "")
        self.assertFalse(empty._supplier_dfe_documents())
        partner = self.env["res.partner"].create(
            {"name": "No VAT", "company_id": False, "is_company": True}
        )
        order = self._purchase_order(partner, [self._purchase_line(self.product)])
        self.assertEqual(order._supplier_digits(), "")
        self.assertFalse(order._supplier_dfe_documents())
        order.button_confirm()
        with self.assertRaisesRegex(UserError, "Choose a DF-e"):
            order.with_context(lang="en_US").action_import_preselected_dfe_bill()

    def test_an_unmapped_unit_comes_from_the_product(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "93013")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "93013",
            [
                {
                    "product_id": self.product.id,
                    "name": "Unit from product",
                    "quantity": 1.0,
                    "price_unit": 12.0,
                }
            ],
        )
        fiscal.fiscal_line_ids.uom_id = False
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        order._complete_dfe_fiscal_lines(False)
        order._complete_dfe_fiscal_lines(fiscal)
        self.assertEqual(fiscal.fiscal_line_ids.uom_id, self.product.uom_po_id)
        loose = self._fiscal_document(
            _nfe_access_key(SUPPLIER_CNPJ, "93016"),
            supplier,
            "93016",
            [
                {
                    "name": "Loose service",
                    "quantity": 1.0,
                    "price_unit": 9.0,
                    "uom_id": False,
                }
            ],
        )
        order._complete_dfe_fiscal_lines(loose)
        self.assertEqual(loose.fiscal_line_ids.product_id, self.product)
        self.assertEqual(loose.fiscal_line_ids.uom_id, self.product.uom_po_id)
        document = self._inbox(key, supplier, "93013")
        self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
                "fiscal_document_id": fiscal.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Changed on the bill",
                            "quantity": 1.0,
                            "price_unit": 12.0,
                            "fiscal_document_line_id": fiscal.fiscal_line_ids.id,
                        }
                    ),
                    Command.create(
                        {
                            "name": "Without a fiscal line",
                            "quantity": 1.0,
                            "price_unit": 1.0,
                        }
                    ),
                ],
            }
        )
        order.button_confirm()
        order._dfe_vendor_bill(document)
        action = document.with_context(
            purchase_order_id=order.id
        ).action_import_vendor_bill_for_purchase()
        self.assertEqual(action["tag"], "display_notification")
        self.assertEqual(action["params"]["next"]["tag"], "soft_reload")
        order.partner_ref = "REF93013"
        order.order_line.partner_order = False
        order.order_line.partner_order_line = "1"
        self.assertEqual(
            order._xped_purchase_lines("REF93013", "1"),
            order.order_line,
        )
        issqn = self.env.ref("l10n_br_fiscal.tax_issqn_2", raise_if_not_found=False)
        if issqn:
            order.order_line.fiscal_operation_line_id = False
            order.order_line._apply_dfe_fiscal_taxes(self.env["l10n_br_fiscal.tax"])
            order.order_line._apply_dfe_fiscal_taxes(issqn)
            self.assertEqual(order.order_line.fiscal_tax_ids, issqn)

    def test_the_wizard_explains_a_missing_supplier_product_and_line(self):
        wizard = self._wizard()
        wizard.partner_id = False
        self.assertIn(
            "supplier",
            wizard.with_context(lang="en_US").warning,
        )
        with self.assertRaisesRegex(UserError, "supplier"):
            wizard.with_context(lang="en_US").action_confirm()
        wizard.partner_id = self.partner
        wizard.line_ids.product_id = False
        self.assertIn("Map a product", wizard.with_context(lang="en_US").warning)
        wizard.line_ids.unlink()
        self.assertFalse(wizard.warning)
        with self.assertRaisesRegex(UserError, "no line"):
            wizard.with_context(lang="en_US").action_confirm()
        again = self._wizard()
        again.action_confirm()
        reopened = again.action_confirm()
        self.assertEqual(reopened["res_id"], self.document.purchase_order_id.id)
        line = again.line_ids[:1]
        line.product_id = False
        line._onchange_product_id()
        preview_line = self.env["l10n_br_fiscal_dfe.purchase.wizard.line"].new(
            {
                "product_id": self.product.id,
                "name": False,
                "uom_id": False,
            }
        )
        preview_line._onchange_product_id()
        self.assertEqual(preview_line.uom_id, self.product.uom_po_id)
        self.assertEqual(preview_line.name, self.product.display_name)
        denied = self._inbox(
            "352001595943150001575500100000009300000015",
            self.partner,
            "93015",
            state="2",
        )
        blocked = self._wizard()
        blocked.dfe_document_id = denied
        with self.assertRaisesRegex(UserError, "denied"):
            blocked.with_context(lang="en_US").action_confirm()
        bare = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": "352001595943150001575500100000009300000014",
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "partner_id": self.partner.id,
            }
        )
        with self.assertRaisesRegex(UserError, "DF-e is completed"):
            self.env["l10n_br_fiscal_dfe.purchase.wizard"].with_context(
                lang="en_US"
            )._import_wizard_from_document(bare)
        preview = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "company_id": self.company.id,
                "document_type": "SE",
                "amount_total": 15.0,
            }
        )
        purchase_wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].with_context(
            lang="en_US"
        )
        lines = purchase_wizard._lines_from_import_wizard(preview)
        if "product_id" in preview._fields:
            self.assertEqual(lines[0]["name"], "Service")
            if "nfse_service_description" in preview._fields:
                preview.nfse_service_description = "SERVICO MOCK"
                lines = purchase_wizard._lines_from_import_wizard(preview)
                self.assertEqual(lines[0]["name"], "SERVICO MOCK")
            preview.product_id = self.product
            lines = purchase_wizard._lines_from_import_wizard(preview)
            self.assertEqual(lines[0]["product_id"], self.product.id)
        else:
            self.assertEqual(lines, [])

    def _hook_partner(self):
        return self.env["res.partner"].create(
            {
                "name": "Hook supplier",
                "company_id": False,
                "is_company": True,
            }
        )

    def _hook_bill(self, partner, fiscal, product=None, price=80.0, name="Hook line"):
        line_vals = {
            "name": name,
            "quantity": 1.0,
            "price_unit": price,
            "fiscal_document_line_id": fiscal.fiscal_line_ids[:1].id,
        }
        if product:
            line_vals["product_id"] = product.id
        return (
            self.env["account.move"]
            .with_company(self.company)
            .create(
                {
                    "move_type": "in_invoice",
                    "partner_id": partner.id,
                    "company_id": self.company.id,
                    "fiscal_document_id": fiscal.id,
                    "invoice_line_ids": [Command.create(line_vals)],
                }
            )
        )

    def _hook_wizard(self):
        return self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": self.company.id}
        )

    def test_the_bill_wizard_links_the_xped_line(self):
        supplier = self._hook_partner()
        key = _nfe_access_key(SUPPLIER_CNPJ, "94011")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "94011",
            [
                {
                    "product_id": self.product.id,
                    "name": "Referenced",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                    "partner_order": "PO-HOOK",
                    "partner_order_line": "1",
                }
            ],
        )
        order = self._purchase_order(
            supplier,
            [self._purchase_line(self.product, xped="PO-HOOK", item="1")],
            confirm=True,
        )
        bill = self._hook_bill(supplier, fiscal, self.product)
        self._hook_wizard()._link_purchase_order_lines(bill, fiscal)
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertEqual(fiscal.fiscal_line_ids.partner_order, "PO-HOOK")
        self.assertEqual(fiscal.fiscal_line_ids.partner_order_line, "1")

    def test_the_bill_wizard_links_one_service_line_without_xped(self):
        supplier = self._hook_partner()
        key = _nfe_access_key(SUPPLIER_CNPJ, "94012")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "94012",
            [
                {
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        fiscal.fiscal_line_ids.write(
            {"product_id": False, "uom_id": False, "name": "SERVICO MOCK"}
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(self.product, price=10.0)], confirm=True
        )
        bill = self._hook_bill(supplier, fiscal, product=None, name="SERVICO MOCK")
        self._hook_wizard()._link_purchase_order_lines(bill, fiscal)
        self.assertEqual(bill.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertEqual(bill.invoice_line_ids.product_id, self.product)
        self.assertEqual(bill.invoice_line_ids.price_unit, 80.0)
        self.assertEqual(bill.invoice_line_ids.name, "SERVICO MOCK")

    def test_the_bill_wizard_skips_a_line_with_nothing_to_invoice(self):
        supplier = self._hook_partner()
        key = _nfe_access_key(SUPPLIER_CNPJ, "94013")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "94013",
            [
                {
                    "product_id": self.product.id,
                    "name": "First",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                    "partner_order": "PO-INVOICED",
                    "partner_order_line": "1",
                }
            ],
        )
        order = self._purchase_order(
            supplier,
            [self._purchase_line(self.product, xped="PO-INVOICED", item="1")],
            confirm=True,
        )
        first = self._hook_bill(supplier, fiscal, self.product, name="First")
        self._hook_wizard()._link_purchase_order_lines(first, fiscal)
        self.assertEqual(first.invoice_line_ids.purchase_line_id, order.order_line)
        self.env.cr.execute(
            "UPDATE account_move SET state = 'posted' WHERE id = %s", (first.id,)
        )
        order.order_line.invalidate_recordset()
        second_key = _nfe_access_key(SUPPLIER_CNPJ, "94014")
        second_fiscal = self._fiscal_document(
            second_key,
            supplier,
            "94014",
            [
                {
                    "product_id": self.product.id,
                    "name": "Second",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                    "partner_order": "PO-INVOICED",
                    "partner_order_line": "1",
                }
            ],
        )
        second = self._hook_bill(supplier, second_fiscal, self.product, name="Second")
        self._hook_wizard()._link_purchase_order_lines(second, second_fiscal)
        self.assertFalse(second.invoice_line_ids.purchase_line_id)

    def _import_bill(self, partner, product, reference, item, number):
        operation = self.env.ref("l10n_br_fiscal.fo_compras")
        operation_line = self.env.ref("l10n_br_fiscal.fo_compras_compras")
        document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": self.company.id,
                "fiscal_operation_id": operation.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "document_serie": "1",
                "document_number": number,
                "document_date": fields.Date.today(),
                "issuer": "partner",
                "partner_id": partner.id,
                "fiscal_operation_type": "in",
                "imported_document": True,
            }
        )
        self.env["l10n_br_fiscal.document.line"].create(
            {
                "document_id": document.id,
                "name": product.name,
                "product_id": product.id,
                "quantity": 1.0,
                "uom_id": product.uom_id.id,
                "price_unit": 10.0,
                "fiscal_operation_type": "in",
                "fiscal_operation_id": operation.id,
                "fiscal_operation_line_id": operation_line.id,
                "partner_order": reference,
                "partner_order_line": item,
            }
        )
        move_form = (
            self.env["account.move"]
            .with_company(self.company)
            .sudo()
            .import_fiscal_document(document, move_type="in_invoice")
        )
        return self.env["account.move"].sudo().browse(move_form.id)

    def test_import_links_the_xped_stored_on_the_purchase_line(self):
        supplier = self._hook_partner()
        order = self._purchase_order(
            supplier,
            [self._purchase_line(self.product, xped="OC-9981", item="20")],
            confirm=True,
        )
        move = self._import_bill(supplier, self.product, "OC-9981", "20", "94021")
        self.assertEqual(move.invoice_line_ids.purchase_line_id, order.order_line)
        fiscal_line = move.invoice_line_ids.fiscal_document_line_id
        self.assertEqual(fiscal_line.partner_order, "OC-9981")
        self.assertEqual(fiscal_line.partner_order_line, "20")

    def test_import_keeps_the_position_link(self):
        supplier = self._hook_partner()
        other = self.env["product.product"].create(
            {"name": "Other position item", "purchase_ok": True, "type": "consu"}
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, item="9"),
                self._purchase_line(other, price=50.0, item="1"),
            ],
            confirm=True,
        )
        move = self._import_bill(supplier, self.product, order.name, "1", "94022")
        position = order.order_line.filtered(
            lambda line: line.product_id == self.product
        )
        self.assertEqual(move.invoice_line_ids.purchase_line_id, position)
        fiscal_line = move.invoice_line_ids.fiscal_document_line_id
        self.assertEqual(fiscal_line.partner_order, order.name)
        self.assertEqual(fiscal_line.partner_order_line, "1")

    def test_import_does_not_link_a_product_from_another_position(self):
        supplier = self._hook_partner()
        other = self.env["product.product"].create(
            {"name": "Second position item", "purchase_ok": True, "type": "consu"}
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product),
                self._purchase_line(other, price=50.0),
            ],
            confirm=True,
        )
        move = self._import_bill(supplier, other, order.name, "1", "94023")
        self.assertFalse(move.invoice_line_ids.purchase_line_id)

    def test_a_linked_bill_line_stays_out_of_the_new_order(self):
        supplier = self._hook_partner()
        other = self.env["product.product"].create(
            {"name": "Unlinked inbox item", "purchase_ok": True, "type": "consu"}
        )
        key = _nfe_access_key(SUPPLIER_CNPJ, "94031")
        fiscal = self._fiscal_document(
            key,
            supplier,
            "94031",
            [
                {
                    "product_id": self.product.id,
                    "name": "Already linked",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                },
                {
                    "product_id": other.id,
                    "name": "Still open",
                    "quantity": 1.0,
                    "price_unit": 40.0,
                },
            ],
        )
        existing = self._purchase_order(
            supplier, [self._purchase_line(self.product)], confirm=True
        )
        kept = fiscal.fiscal_line_ids.filtered(
            lambda line: line.name == "Already linked"
        )
        free = fiscal.fiscal_line_ids.filtered(lambda line: line.name == "Still open")
        bill = (
            self.env["account.move"]
            .with_company(self.company)
            .create(
                {
                    "move_type": "in_invoice",
                    "partner_id": supplier.id,
                    "company_id": self.company.id,
                    "fiscal_document_id": fiscal.id,
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "name": "Already linked",
                                "quantity": 1.0,
                                "price_unit": 80.0,
                                "fiscal_document_line_id": kept.id,
                                "purchase_line_id": existing.order_line.id,
                            }
                        ),
                        Command.create(
                            {
                                "product_id": other.id,
                                "name": "Still open",
                                "quantity": 1.0,
                                "price_unit": 40.0,
                                "fiscal_document_line_id": free.id,
                            }
                        ),
                    ],
                }
            )
        )
        order = self._hook_wizard()._create_purchase_order_from_bill(
            bill, fiscal, self.env["l10n_br_fiscal_dfe.document"]
        )
        linked = bill.invoice_line_ids.filtered(
            lambda line: line.name == "Already linked"
        )
        opened = bill.invoice_line_ids.filtered(lambda line: line.name == "Still open")
        self.assertEqual(linked.purchase_line_id, existing.order_line)
        self.assertEqual(order.order_line.product_id, other)
        self.assertEqual(opened.purchase_line_id, order.order_line)
        self.assertFalse(kept.partner_order)
        self.assertEqual(free.partner_order, order.name)
        self.assertEqual(free.partner_order_line, "1")

    def _source_cancel_purchase_alerts(self, order):
        activity_type = self.env.ref(
            "l10n_br_purchase_dfe.mail_activity_dfe_linked_order_cancelled_at_source"
        )
        return order.activity_ids.filtered(
            lambda activity: activity.activity_type_id == activity_type
        )

    def _source_cancel_purchase_notes(self, order):
        return order.message_ids.filtered(
            lambda message: "cancelled at the source" in (message.body or "")
        )

    def test_a_linked_order_is_alerted_when_the_source_cancels(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "91021")
        inbox = self._inbox(key, supplier, "91021")
        inbox.document_amount = 80.0
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        order.dfe_document_id = inbox
        order.user_id = self.env.user
        bill = (
            self.env["account.move"]
            .with_company(self.company)
            .create(
                {
                    "move_type": "in_invoice",
                    "partner_id": supplier.id,
                    "company_id": self.company.id,
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "name": "Linked draft",
                                "quantity": 1.0,
                                "price_unit": 80.0,
                                "purchase_line_id": order.order_line.id,
                            }
                        )
                    ],
                }
            )
        )

        inbox.with_context(lang="en_US").document_state = "3"

        self.assertEqual(order.state, "draft")
        self.assertEqual(bill.state, "draft")
        alerts = self._source_cancel_purchase_alerts(order)
        self.assertEqual(len(alerts), 1)
        self.assertEqual(alerts.user_id, self.env.user)
        body = self._source_cancel_purchase_notes(order)[:1].body
        amount = formatLang(
            inbox.env,
            inbox.document_amount,
            currency_obj=inbox.currency_id,
        )
        self.assertIn(key, body)
        self.assertIn(supplier.display_name, body)
        self.assertIn(
            amount.replace("\xa0", " "),
            str(body).replace("&nbsp;", " ").replace("\xa0", " "),
        )
        self.assertIn(order.name, body)
        self.assertIn(bill.display_name, body)
        self.assertIn("Source: SEFAZ (NF-e)", body)

        alert_count = len(alerts)
        note_count = len(order.message_ids)
        inbox.with_context(lang="en_US").document_state = "3"
        self.assertEqual(len(self._source_cancel_purchase_alerts(order)), alert_count)
        self.assertEqual(len(order.message_ids), note_count)

    def test_a_cancelled_purchase_order_is_not_alerted(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "91022")
        inbox = self._inbox(key, supplier, "91022")
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        order.dfe_document_id = inbox
        order.button_cancel()

        inbox.with_context(lang="en_US").document_state = "3"

        self.assertEqual(order.state, "cancel")
        self.assertFalse(self._source_cancel_purchase_alerts(order))
        self.assertFalse(self._source_cancel_purchase_notes(order))

    def test_a_posted_vendor_bill_does_not_alert_the_purchase_order(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "91023")
        inbox = self._inbox(key, supplier, "91023")
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        order.dfe_document_id = inbox
        fiscal = self._fiscal_document(
            key,
            supplier,
            "91023",
            [
                {
                    "product_id": self.product.id,
                    "name": "Posted service",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        move = (
            self.env["account.move"]
            .with_company(self.company)
            .create(
                {
                    "move_type": "in_invoice",
                    "partner_id": supplier.id,
                    "company_id": self.company.id,
                    "fiscal_document_id": fiscal.id,
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "product_id": self.product.id,
                                "name": "Posted service",
                                "quantity": 1.0,
                                "price_unit": 80.0,
                            }
                        )
                    ],
                }
            )
        )
        self.env.cr.execute(
            "UPDATE account_move SET state = 'posted' WHERE id = %s", (move.id,)
        )
        move.invalidate_recordset()

        inbox.with_context(lang="en_US").document_state = "3"

        self.assertEqual(order.state, "draft")
        self.assertFalse(self._source_cancel_purchase_alerts(order))
        self.assertFalse(self._source_cancel_purchase_notes(order))

    def test_the_linked_order_alert_escapes_the_supplier_name(self):
        supplier = self.env["res.partner"].create(
            {
                "name": "<script>alert(1)</script>",
                "company_id": False,
                "is_company": True,
            }
        )
        key = _nfe_access_key(ISSUER_CNPJ, "91024")
        inbox = self._inbox(key, supplier, "91024")
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        order.dfe_document_id = inbox

        inbox.with_context(lang="en_US").document_state = "3"

        body = self._source_cancel_purchase_notes(order)[:1].body
        self.assertNotIn("<script>", body)
        self.assertIn("&lt;script&gt;", body)

    def test_unlinking_the_dfe_leaves_the_purchase_lines(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92019"),
            supplier,
            "92019",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        line = order.order_line
        order.action_link_dfe(document)
        self.assertTrue(order.dfe_show_unlink)
        self.assertEqual(order.dfe_access_key, document.access_key)
        self.assertIn("92019", order.dfe_document_display)
        order.action_unlink_dfe()
        self.assertFalse(order.dfe_document_id)
        self.assertEqual(order.order_line, line)
        self.assertFalse(order.dfe_show_unlink)
        self.assertFalse(order.dfe_show_fill_linked)
        self.assertEqual(document.utilization, "available")
        with self.assertRaisesRegex(UserError, "not linked"):
            order.with_context(lang="en_US").action_unlink_dfe()

    def test_unlink_refuses_when_a_vendor_bill_exists(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92020"),
            supplier,
            "92020",
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(self.product)], confirm=True
        )
        order.action_link_dfe(document)
        self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "invoice_origin": order.name,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "quantity": 1.0,
                            "price_unit": 80.0,
                            "purchase_line_id": order.order_line.id,
                        }
                    )
                ],
            }
        )
        order.invalidate_recordset(["invoice_ids", "dfe_show_unlink", "invoice_status"])
        self.assertFalse(order.dfe_show_unlink)
        with self.assertRaisesRegex(UserError, "Cancel the vendor bill"):
            order.with_context(lang="en_US").action_unlink_dfe()
        self.assertEqual(order.dfe_document_id, document)
        unmatched = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "invoice_origin": order.name,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "quantity": 1.0,
                            "price_unit": 80.0,
                        }
                    )
                ],
            }
        )
        order.invoice_ids.button_cancel()
        order.invalidate_recordset(["invoice_ids", "dfe_show_unlink", "invoice_status"])
        self.assertFalse(
            order.invoice_ids.filtered(lambda move: move.state != "cancel")
        )
        self.assertEqual(unmatched.state, "draft")
        self.assertFalse(order.dfe_show_unlink)
        with self.assertRaisesRegex(UserError, "Cancel the vendor bill"):
            order.with_context(lang="en_US").action_unlink_dfe()

    def test_candidate_reason_warns_when_the_amount_differs(self):
        supplier = self._supplier()
        matching = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92021"),
            supplier,
            "92021",
        )
        other = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92022"),
            supplier,
            "92022",
        )
        matching.document_amount = 80.0
        other.document_amount = 120.0
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        listed_matching = matching.with_context(
            dfe_purchase_order_id=order.id,
            dfe_purchase_order_state=order.state,
            lang="en_US",
        )
        listed_other = other.with_context(
            dfe_purchase_order_id=order.id,
            dfe_purchase_order_state=order.state,
            lang="en_US",
        )
        listed_matching.invalidate_recordset(
            ["dfe_bill_block_reason", "dfe_candidate_reason"]
        )
        listed_other.invalidate_recordset(
            ["dfe_bill_block_reason", "dfe_candidate_reason"]
        )
        self.assertFalse(listed_matching.dfe_bill_block_reason)
        self.assertFalse(listed_matching.dfe_candidate_reason)
        self.assertFalse(listed_other.dfe_bill_block_reason)
        self.assertIn("differs", listed_other.dfe_candidate_reason)
        action = order.action_view_dfe_candidates()
        self.assertEqual(action["name"], "DF-es")

    def test_link_from_the_candidate_list_reloads_the_order(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92023"),
            supplier,
            "92023",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        action = document.with_context(
            purchase_order_id=order.id
        ).action_link_dfe_for_purchase()
        self.assertEqual(action["tag"], "soft_reload")
        self.assertEqual(order.dfe_document_id, document)

    def _fill_from_preview(self, order, document, product, purchase_line=None):
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": document.id,
                "purchase_order_id": order.id,
                "partner_id": order.partner_id.id,
                "fiscal_operation_id": False,
                "line_ids": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "name": product.display_name,
                            "quantity": 1.0,
                            "uom_id": product.uom_po_id.id,
                            "price_unit": purchase_line.price_unit
                            if purchase_line
                            else 80.0,
                            "purchase_line_id": purchase_line.id
                            if purchase_line
                            else False,
                        }
                    )
                ],
            }
        )
        wizard.action_confirm()
        return wizard

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_updates_only_the_unique_product_and_keeps_the_other_line(self):
        supplier = self._supplier()
        other = self.env["product.product"].create(
            {
                "name": "Second inbox item",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        first_document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92101"),
            supplier,
            "92101",
        )
        second_document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92102"),
            supplier,
            "92102",
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, price=10.0),
                self._purchase_line(other, price=20.0),
            ],
        )
        first_line = order.order_line.filtered(
            lambda line: line.product_id == self.product
        )
        second_line = order.order_line.filtered(lambda line: line.product_id == other)
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": first_document.id,
                "purchase_order_id": order.id,
                "partner_id": supplier.id,
                "fiscal_operation_id": False,
                "line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "First note",
                            "quantity": 1.0,
                            "uom_id": self.product.uom_po_id.id,
                            "price_unit": 11.0,
                        }
                    )
                ],
            }
        )
        wizard._apply_unique_product_lines(order)
        self.assertEqual(wizard.line_ids.purchase_line_id, first_line)
        wizard.action_confirm()
        self.assertEqual(order.order_line, first_line | second_line)
        self.assertEqual(first_line.name, "First note")
        self.assertEqual(second_line.product_id, other)
        self.assertEqual(first_line.dfe_document_id, first_document)
        self.assertFalse(second_line.dfe_document_id)
        listed = (first_document | second_document).with_context(
            dfe_purchase_order_id=order.id,
            dfe_purchase_order_state=order.state,
            purchase_order_id=order.id,
        )
        listed.invalidate_recordset(["dfe_filled", "dfe_filled_label"])
        first_listed = listed.filtered(lambda doc: doc == first_document)
        second_listed = listed.filtered(lambda doc: doc == second_document)
        self.assertTrue(first_listed.dfe_filled)
        self.assertEqual(
            first_listed.with_context(lang="en_US").dfe_filled_label, "Filled"
        )
        self.assertFalse(second_listed.dfe_filled)
        self.assertFalse(second_listed.dfe_filled_label)
        self._fill_from_preview(order, second_document, other, second_line)
        self.assertEqual(order.dfe_document_ids, first_document | second_document)
        self.assertEqual(second_line.dfe_document_id, second_document)
        self.assertEqual(len(order.order_line), 2)
        listed.invalidate_recordset(["dfe_filled", "dfe_filled_label"])
        self.assertTrue(all(listed.mapped("dfe_filled")))
        self.assertEqual(
            set(listed.with_context(lang="en_US").mapped("dfe_filled_label")),
            {"Filled"},
        )

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_asks_for_the_purchase_line_when_the_product_repeats(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92103"),
            supplier,
            "92103",
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, price=10.0),
                self._purchase_line(self.product, price=12.0),
            ],
        )
        wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": document.id,
                "purchase_order_id": order.id,
                "partner_id": supplier.id,
                "fiscal_operation_id": False,
                "line_ids": [
                    Command.create(
                        {
                            "product_id": self.product.id,
                            "name": "Repeated product",
                            "quantity": 1.0,
                            "uom_id": self.product.uom_po_id.id,
                            "price_unit": 15.0,
                        }
                    )
                ],
            }
        )
        wizard._apply_unique_product_lines(order)
        self.assertFalse(wizard.line_ids.purchase_line_id)
        chosen = order.order_line[0]
        wizard.line_ids.purchase_line_id = chosen
        wizard.action_confirm()
        self.assertEqual(len(order.order_line), 2)
        self.assertEqual(chosen.name, "Repeated product")
        self.assertEqual(chosen.price_unit, 15.0)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_a_mixed_order_keeps_the_service_line_after_the_goods_fill(self):
        supplier = self._supplier()
        service = self.env["product.product"].create(
            {
                "name": "Mixed service",
                "type": "service",
                "purchase_ok": True,
            }
        )
        goods_document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92104"),
            supplier,
            "92104",
        )
        service_document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92105"),
            supplier,
            "92105",
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, price=10.0),
                self._purchase_line(service, price=30.0),
            ],
        )
        goods_line = order.order_line.filtered(
            lambda line: line.product_id == self.product
        )
        service_line = order.order_line.filtered(
            lambda line: line.product_id == service
        )
        self._fill_from_preview(order, goods_document, self.product, goods_line)
        self.assertEqual(service_line.product_id, service)
        self.assertEqual(service_line.price_unit, 30.0)
        self._fill_from_preview(order, service_document, service, service_line)
        self.assertEqual(order.dfe_document_ids, goods_document | service_document)
        self.assertEqual(len(order.order_line), 2)

    def test_two_goods_notes_import_onto_the_same_order(self):
        supplier = self._supplier()
        other = self.env["product.product"].create(
            {
                "name": "Second imported item",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        first_key = _nfe_access_key(SUPPLIER_CNPJ, "92106")
        second_key = _nfe_access_key(SUPPLIER_CNPJ, "92107")
        first = self._inbox(first_key, supplier, "92106")
        second = self._inbox(second_key, supplier, "92107")
        self._fiscal_document(
            first_key,
            supplier,
            "92106",
            [
                {
                    "product_id": self.product.id,
                    "name": "First goods",
                    "quantity": 1.0,
                    "price_unit": 10.0,
                }
            ],
        )
        self._fiscal_document(
            second_key,
            supplier,
            "92107",
            [
                {
                    "product_id": other.id,
                    "name": "Second goods",
                    "quantity": 1.0,
                    "price_unit": 20.0,
                }
            ],
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, price=10.0),
                self._purchase_line(other, price=20.0),
            ],
            confirm=True,
        )
        order.action_import_dfe_bill(first)
        order.action_import_dfe_bill(second)
        self.assertEqual(order.dfe_document_ids, first | second)
        bills = order.invoice_ids.filtered(lambda move: move.state != "cancel")
        self.assertEqual(len(bills), 2)
        self.assertEqual(
            set(bills.invoice_line_ids.purchase_line_id.ids),
            set(order.order_line.ids),
        )
        self.assertFalse(order.dfe_line_warning)

    def test_import_all_ready_notes_creates_one_bill_each(self):
        supplier = self._supplier()
        other = self.env["product.product"].create(
            {
                "name": "Second bulk item",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        first_key = _nfe_access_key(SUPPLIER_CNPJ, "92112")
        second_key = _nfe_access_key(SUPPLIER_CNPJ, "92113")
        first = self._inbox(first_key, supplier, "92112")
        second = self._inbox(second_key, supplier, "92113")
        self._fiscal_document(
            first_key,
            supplier,
            "92112",
            [
                {
                    "product_id": self.product.id,
                    "name": "First bulk goods",
                    "quantity": 1.0,
                    "price_unit": 10.0,
                }
            ],
        )
        self._fiscal_document(
            second_key,
            supplier,
            "92113",
            [
                {
                    "product_id": other.id,
                    "name": "Second bulk goods",
                    "quantity": 1.0,
                    "price_unit": 20.0,
                }
            ],
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, price=10.0),
                self._purchase_line(other, price=20.0),
            ],
        )
        self.assertFalse(order.dfe_show_import_all)
        with self.assertRaisesRegex(UserError, "Choose a DF-e"):
            order.with_context(lang="en_US").action_import_eligible_dfe_bills()
        order.button_confirm()
        order.invalidate_recordset(["dfe_show_import_all"])
        self.assertTrue(order.dfe_show_import_all)
        order.action_import_eligible_dfe_bills()
        self.assertEqual(order.dfe_document_ids, first | second)
        bills = order.invoice_ids.filtered(lambda move: move.state != "cancel")
        self.assertEqual(len(bills), 2)
        self.assertEqual(
            set(bills.invoice_line_ids.purchase_line_id.ids),
            set(order.order_line.ids),
        )
        self.assertFalse(order.dfe_line_warning)
        order.invalidate_recordset(["dfe_show_import_all", "invoice_ids"])
        self.assertFalse(order.dfe_show_import_all)

    def test_banner_import_bills_only_the_linked_note(self):
        supplier = self._supplier()
        other = self.env["product.product"].create(
            {
                "name": "Unlinked banner item",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        first_key = _nfe_access_key(SUPPLIER_CNPJ, "92114")
        second_key = _nfe_access_key(SUPPLIER_CNPJ, "92115")
        first = self._inbox(first_key, supplier, "92114")
        second = self._inbox(second_key, supplier, "92115")
        self._fiscal_document(
            first_key,
            supplier,
            "92114",
            [
                {
                    "product_id": self.product.id,
                    "name": "Linked banner goods",
                    "quantity": 1.0,
                    "price_unit": 10.0,
                }
            ],
        )
        self._fiscal_document(
            second_key,
            supplier,
            "92115",
            [
                {
                    "product_id": other.id,
                    "name": "Unlinked banner goods",
                    "quantity": 1.0,
                    "price_unit": 20.0,
                }
            ],
        )
        order = self._purchase_order(
            supplier, [self._purchase_line(self.product, price=10.0)]
        )
        order.action_link_dfe(first)
        order.button_confirm()
        order.invalidate_recordset(["dfe_show_import_all", "dfe_eligible_count"])
        self.assertEqual(order.dfe_eligible_count, 2)
        self.assertTrue(order.dfe_show_import_all)
        order.action_import_eligible_dfe_bills()
        self.assertEqual(order.dfe_document_ids, first)
        bills = self.env["account.move"].search(
            [
                (
                    "fiscal_document_id.document_key",
                    "in",
                    [first.access_key, second.access_key],
                ),
                ("state", "!=", "cancel"),
            ]
        )
        self.assertEqual(len(bills), 1)
        self.assertEqual(bills.fiscal_document_id.document_key, first.access_key)
        self.assertEqual(bills.invoice_line_ids.purchase_line_id, order.order_line)
        self.assertFalse(order.dfe_line_warning)
        self.assertEqual(second.utilization, "available")
        order.invalidate_recordset(["dfe_show_import_all"])
        self.assertFalse(order.dfe_show_import_all)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_two_service_notes_bill_one_line_each(self):
        import_wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        if not hasattr(import_wizard, "_nfse_tax_vals"):
            self.skipTest("national NFS-e import is not installed")
        issuer = self.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", ISSUER_CNPJ)],
            limit=1,
        )
        if not issuer:
            issuer = self.env["res.partner"].create(
                {
                    "name": "NFS-e issuer",
                    "vat": "31.282.204/0001-96",
                    "country_id": self.env.ref("base.br").id,
                    "is_company": True,
                }
            )
        default_service = self.env["product.product"].create(
            {
                "name": "Company default two notes",
                "type": "service",
                "purchase_ok": True,
            }
        )
        if "nfse_import_product_id" in self.company._fields:
            self.company.nfse_import_product_id = default_service
        development = self.env["product.product"].create(
            {
                "name": "Development two notes",
                "type": "service",
                "purchase_ok": True,
            }
        )
        training = self.env["product.product"].create(
            {
                "name": "Training two notes",
                "type": "service",
                "purchase_ok": True,
            }
        )
        first = self._inbox(
            "1" * 49 + "2",
            issuer,
            "92108",
            content=_service_nfse_xml("1" * 49 + "2", number="92108", amount="16.00"),
        )
        second = self._inbox(
            "1" * 49 + "3",
            issuer,
            "92109",
            content=_service_nfse_xml("1" * 49 + "3", number="92109", amount="4.00"),
        )
        order = self._purchase_order(
            issuer,
            [
                self._purchase_line(development, price=16.0),
                self._purchase_line(training, price=4.0),
            ],
        )
        development_line = order.order_line.filtered(
            lambda line: line.product_id == development
        )
        training_line = order.order_line.filtered(
            lambda line: line.product_id == training
        )
        first_action = order.action_fill_dfe(first)
        first_wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(
            first_action["res_id"]
        )
        self.assertFalse(first_wizard.line_ids.purchase_line_id)
        first_wizard.line_ids.product_id = development
        first_wizard.line_ids.purchase_line_id = development_line
        first_wizard.action_confirm()
        second_action = order.action_fill_dfe(second)
        second_wizard = self.env["l10n_br_fiscal_dfe.purchase.wizard"].browse(
            second_action["res_id"]
        )
        second_wizard.line_ids.product_id = training
        second_wizard.line_ids.purchase_line_id = training_line
        second_wizard.action_confirm()
        self.assertEqual(len(order.order_line), 2)
        order.button_confirm()
        order.action_import_dfe_bill(first)
        order.action_import_dfe_bill(second)
        bills = self.env["account.move"].search(
            [
                (
                    "fiscal_document_id.document_key",
                    "in",
                    [first.access_key, second.access_key],
                ),
                ("state", "!=", "cancel"),
            ]
        )
        self.assertEqual(len(bills), 2)
        self.assertEqual(development_line.qty_invoiced, 1.0)
        self.assertEqual(training_line.qty_invoiced, 1.0)
        self.assertFalse(order.dfe_line_warning)

    def test_unlinking_one_of_two_notes_keeps_the_other(self):
        supplier = self._supplier()
        first = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92110"),
            supplier,
            "92110",
        )
        second = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92111"),
            supplier,
            "92111",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        order.action_link_dfe(first)
        order.action_link_dfe(second)
        self.assertFalse(order.dfe_show_unlink)
        with self.assertRaisesRegex(UserError, "Choose the DF-e"):
            order.with_context(lang="en_US").action_unlink_dfe()
        first.with_context(purchase_order_id=order.id).action_unlink_dfe_for_purchase()
        self.assertEqual(order.dfe_document_ids, second)
        self.assertEqual(order.order_line.product_id, self.product)
        self.assertEqual(first.utilization, "available")
        self.assertEqual(second.utilization, "linked")
        self.assertTrue(order.dfe_show_unlink)
        self.assertTrue(order.dfe_show_fill_linked)
        self.assertFalse(order.dfe_show_fill)
        self.assertFalse(order.dfe_banner_filled)

    def test_the_banner_fills_the_only_linked_dfe_when_several_are_eligible(self):
        supplier = self._supplier()
        linked = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92112"),
            supplier,
            "92112",
        )
        self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92113"),
            supplier,
            "92113",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        self.assertFalse(order.dfe_show_fill)
        self.assertFalse(order.dfe_show_fill_linked)
        order.action_link_dfe(linked)
        self.assertEqual(order.dfe_eligible_count, 2)
        self.assertTrue(order.dfe_show_unlink)
        self.assertFalse(order.dfe_show_fill)
        self.assertTrue(order.dfe_show_fill_linked)
        self.assertFalse(order.dfe_banner_filled)
        order.order_line.dfe_document_id = linked
        order.invalidate_recordset(["dfe_banner_filled"])
        self.assertTrue(order.dfe_banner_filled)
        order.button_confirm()
        order.invalidate_recordset(["dfe_show_fill_linked", "dfe_banner_filled"])
        self.assertFalse(order.dfe_show_fill_linked)

    def test_import_on_the_purchase_bill_keeps_the_invoice_line(self):
        supplier = self._supplier()
        self.product.purchase_method = "purchase"
        order = self._purchase_order(
            supplier,
            [self._purchase_line(self.product, price=80.0)],
            confirm=True,
        )
        order.action_create_invoice()
        bill = order.invoice_ids
        bill_line = bill.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        line_id = bill_line.id
        fiscal = self._fiscal_document(
            _nfe_access_key(SUPPLIER_CNPJ, "94090"),
            supplier,
            "94090",
            [
                {
                    "product_id": self.product.id,
                    "name": "XML item",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        bill._apply_imported_fiscal_document(fiscal)
        bill.invalidate_recordset()
        product_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        self.assertEqual(product_lines.id, line_id)
        self.assertEqual(product_lines.purchase_line_id, order.order_line)
        self.assertEqual(product_lines.product_id, self.product)
        self.assertEqual(product_lines.name, "XML item")

    def test_import_keeps_the_allocated_service_lines_of_the_purchase_bill(self):
        supplier = self._supplier()
        development = self.env["product.product"].create(
            {
                "name": "Development allocation",
                "type": "service",
                "purchase_ok": True,
            }
        )
        training = self.env["product.product"].create(
            {
                "name": "Training allocation",
                "type": "service",
                "purchase_ok": True,
            }
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(development, price=8000.0),
                self._purchase_line(training, price=2000.0),
            ],
            confirm=True,
        )
        order.action_create_invoice()
        bill = order.invoice_ids
        original_ids = set(
            bill.invoice_line_ids.filtered(
                lambda line: line.display_type == "product"
            ).ids
        )
        fiscal = self._fiscal_document(
            _nfe_access_key(SUPPLIER_CNPJ, "94091"),
            supplier,
            "94091",
            [
                {
                    "product_id": development.id,
                    "name": "SERVICO MOCK",
                    "quantity": 1.0,
                    "price_unit": 10000.0,
                }
            ],
        )
        bill._apply_imported_fiscal_document(fiscal, confirm_divergence=True)
        bill.invalidate_recordset()
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        self.assertEqual(set(bill_lines.ids), original_ids)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 2)
        self.assertEqual(
            set(bill_lines.mapped("purchase_line_id")),
            set(order.order_line),
        )

    def test_import_keeps_the_allocated_goods_lines_of_the_purchase_bill(self):
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods bill",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        wireless = self.env["product.product"].create(
            {
                "name": "Wireless goods bill",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        gamer = self.env["product.product"].create(
            {
                "name": "Gamer goods bill",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        wireless.purchase_method = "purchase"
        gamer.purchase_method = "purchase"
        wireless_line = self._purchase_line(wireless, price=50.0)
        wireless_line["product_qty"] = 2.0
        gamer_line = self._purchase_line(gamer, price=50.0)
        gamer_line["product_qty"] = 2.0
        order = self._purchase_order(
            supplier,
            [wireless_line, gamer_line],
            confirm=True,
        )
        order.action_create_invoice()
        bill = order.invoice_ids
        original_ids = set(
            bill.invoice_line_ids.filtered(
                lambda line: line.display_type == "product"
            ).ids
        )
        fiscal = self._fiscal_document(
            _nfe_access_key(SUPPLIER_CNPJ, "94092"),
            supplier,
            "94092",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 4.0,
                    "price_unit": 50.0,
                }
            ],
        )
        bill._apply_imported_fiscal_document(fiscal, confirm_divergence=True)
        bill.invalidate_recordset()
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        self.assertEqual(set(bill_lines.ids), original_ids)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 2)
        self.assertEqual(
            set(bill_lines.mapped("purchase_line_id")),
            set(order.order_line),
        )
        self.assertEqual(set(bill_lines.mapped("product_id")), {wireless, gamer})

    def test_import_keeps_the_allocated_goods_group_lines_of_the_purchase_bill(self):
        supplier = self._supplier()
        optical = self.env["product.product"].create(
            {
                "name": "Optical goods group bill",
                "purchase_ok": True,
                "type": "consu",
            }
        )
        optical.purchase_method = "purchase"
        order = self._goods_group_order(supplier, optical)
        order.action_create_invoice()
        bill = order.invoice_ids
        original_ids = set(
            bill.invoice_line_ids.filtered(
                lambda line: line.display_type == "product"
            ).ids
        )
        fiscal = self._fiscal_document(
            _nfe_access_key(SUPPLIER_CNPJ, "94093"),
            supplier,
            "94093",
            [
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 2.0,
                    "price_unit": 50.0,
                },
                {
                    "product_id": optical.id,
                    "name": "Optical mouse",
                    "quantity": 2.0,
                    "price_unit": 50.0,
                },
            ],
        )
        bill._apply_imported_fiscal_document(fiscal, confirm_divergence=True)
        bill.invalidate_recordset()
        bill_lines = bill.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        self.assertEqual(set(bill_lines.ids), original_ids)
        self.assertEqual(len(bill.fiscal_document_id.fiscal_line_ids), 4)
        self.assertEqual(
            set(bill_lines.mapped("purchase_line_id")),
            set(order.order_line),
        )
        self.assertEqual(set(bill_lines.mapped("product_id")), {optical})
        self.assertEqual(set(bill_lines.mapped("quantity")), {1.0})
