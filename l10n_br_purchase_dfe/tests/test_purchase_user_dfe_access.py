# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

from odoo import Command
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase
from odoo.tools import file_open
from odoo.tools.misc import mute_logger

from .test_dfe_purchase_order import SUPPLIER_CNPJ, _nfe_access_key


@tagged("post_install", "-at_install")
class TestPurchaseUserDfeAccess(TransactionCase):
    """A purchase user must open the order and import the DF-e XML."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = (
            cls.env.ref(
                "l10n_br_base.empresa_lucro_presumido",
                raise_if_not_found=False,
            )
            or cls.env.company
        )
        if cls.company.country_id.code != "BR":
            cls.company.country_id = cls.env.ref("base.br")
        if not cls.company.vat:
            cls.company.vat = "31.282.204/0001-96"
        # NF-e writes autXML only when the company authorizes the accountant.
        # CT-e and MDF-e write it whenever that partner is set. Enabling the
        # NF-e flag covers every create hook that a full install runs during
        # XML import.
        if not cls.company.accountant_id:
            cls.company.accountant_id = cls.env["res.partner"].create(
                {
                    "name": "Purchase DF-e accountant",
                    "vat": "730.144.582-28",
                    "country_id": cls.env.ref("base.br").id,
                }
            )
        if "nfe_authorize_accountant_download_xml" in cls.company._fields:
            cls.company.nfe_authorize_accountant_download_xml = True
        cls.purchase_user = new_test_user(
            cls.env,
            login="l10n_br_purchase_dfe_user",
            groups="purchase.group_purchase_user",
            company_id=cls.company.id,
        )

    def _purchase_env(self):
        return self.env(
            user=self.purchase_user,
            context=dict(
                self.env.context,
                allowed_company_ids=self.company.ids,
                tracking_disable=True,
            ),
        )

    def _supplier(self):
        partner = self.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", SUPPLIER_CNPJ)],
            limit=1,
        )
        if not partner:
            partner = self.env["res.partner"].create(
                {
                    "name": "Candidate supplier",
                    "vat": "59.594.315/0001-57",
                    "country_id": self.env.ref("base.br").id,
                    "is_company": True,
                }
            )
        # The fiscal profile inverse resets tax_framework on create. The
        # fixture XML uses CRT 1, and import writes the partner when they
        # differ. Purchase users cannot write contacts.
        if partner.tax_framework != "1":
            partner.tax_framework = "1"
        return partner

    def _product(self):
        product = self.env["product.product"].search(
            [("default_code", "=", "E-COM11")],
            limit=1,
        )
        if product:
            return product
        return self.env["product.product"].create(
            {
                "name": "Inbox item",
                "default_code": "E-COM11",
                "purchase_ok": True,
                "type": "consu",
                "standard_price": 1.0,
            }
        )

    def _nfe_xml(self, key):
        fixture = "35200159594315000157550010000000012062777161"
        with file_open(
            f"l10n_br_nfe/tests/nfe/v4_00/leiauteNFe/NFe{fixture}.xml",
            "rb",
        ) as handle:
            xml = handle.read()
        xml = xml.replace(fixture.encode(), key.encode())
        return xml.replace(b"<cDV>1</cDV>", f"<cDV>{key[-1]}</cDV>".encode())

    def _inbox(self, key, partner, number, content):
        document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "document_number": number,
                "partner_id": partner.id,
            }
        )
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

    def _confirmed_order(self, partner, product):
        self.company.purchase_fiscal_operation_id = False
        order = (
            self.env["purchase.order"]
            .with_company(self.company)
            .create(
                {
                    "partner_id": partner.id,
                    "company_id": self.company.id,
                    "fiscal_operation_id": False,
                    "order_line": [
                        Command.create(
                            {
                                "product_id": product.id,
                                "name": product.display_name,
                                "product_qty": 1.0,
                                "price_unit": 10.0,
                                "product_uom": product.uom_po_id.id,
                                "fiscal_operation_id": False,
                            }
                        )
                    ],
                }
            )
        )
        order.button_confirm()
        return order

    def test_purchase_user_has_no_fiscal_group(self):
        self.assertFalse(
            self.purchase_user.has_group("l10n_br_fiscal.group_user"),
            "The purchase user must not receive Fiscal User rights.",
        )

    def test_purchase_user_can_read_the_complete_dfe(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "99101")
        document = self._inbox(key, supplier, "99101", b"<nfe/>")
        env = self._purchase_env()
        inbox = env["l10n_br_fiscal_dfe.document"].browse(document.id)
        complete = inbox.dfe_ids.filtered(
            lambda dfe: dfe.document_type_dfe == "complete"
        )
        self.assertTrue(complete)
        self.assertTrue(complete.attachment_id)

    def test_purchase_user_can_read_piscofins_rates(self):
        env = self._purchase_env()
        env["l10n_br_fiscal.tax.pis.cofins"].name_search("", limit=1)
        company = env["res.company"].browse(self.company.id)
        piscofins = company.piscofins_id
        if not piscofins:
            self.skipTest("company has no PIS/COFINS rates")
        self.assertTrue(piscofins.tax_pis_id)
        self.assertTrue(piscofins.tax_cofins_id)

    def test_purchase_user_can_read_invoice_line_agent(self):
        if "account.invoice.line.agent" not in self.env:
            self.skipTest("account_commission_oca is not installed")
        env = self._purchase_env()
        env["account.invoice.line.agent"].check_access("read")
        if "commission" in env:
            env["commission"].check_access("read")

    def test_purchase_user_can_read_payment_lines(self):
        if "account.payment.line" not in self.env:
            self.skipTest("account_payment_order is not installed")
        self._purchase_env()["account.payment.line"].check_access("read")

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_purchase_user_can_import_the_vendor_bill_from_the_xml(self):
        nfe = self.env["ir.module.module"].search(
            [("name", "=", "l10n_br_nfe"), ("state", "=", "installed")],
            limit=1,
        )
        if not nfe:
            self.skipTest("l10n_br_nfe is not installed")
        supplier = self._supplier()
        product = self._product()
        key = _nfe_access_key(SUPPLIER_CNPJ, "99102")
        document = self._inbox(key, supplier, "99102", self._nfe_xml(key))
        order = self._confirmed_order(supplier, product)
        env = self._purchase_env()
        purchase_order = env["purchase.order"].browse(order.id)
        self.assertIn(document, purchase_order.dfe_candidate_ids)
        purchase_order.action_import_dfe_bill(
            env["l10n_br_fiscal_dfe.document"].browse(document.id)
        )
        self.assertEqual(purchase_order.dfe_document_id, document)
        bill = env["account.move"].search(
            [
                ("invoice_line_ids.purchase_line_id", "=", order.order_line.id),
                ("state", "!=", "cancel"),
            ]
        )
        self.assertEqual(len(bill), 1)
        self.assertEqual(
            (bill.fiscal_document_id.document_key or "").replace(" ", ""),
            key,
        )
        self._assert_imported_autxml(env, bill.fiscal_document_id)

    def _assert_imported_autxml(self, env, fiscal_document):
        """Creating the fiscal document writes autXML without Fiscal User."""
        accountant = self.company.accountant_id
        if not accountant:
            return
        autxml_fields = (
            ("l10n_br_nfe.autxml", "nfe40_autXML"),
            ("l10n_br_cte.autxml", "cte40_autXML"),
            ("l10n_br_mdfe.autxml", "mdfe30_autXML"),
        )
        for model_name, field_name in autxml_fields:
            if model_name not in env:
                continue
            partners = fiscal_document[field_name].partner_id
            self.assertIn(
                accountant,
                partners,
                f"{model_name} must authorize the company accountant.",
            )
