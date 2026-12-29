# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

from odoo import Command
from odoo.tests import new_test_user, tagged
from odoo.tests.common import TransactionCase

from .test_dfe_purchase_order import SUPPLIER_CNPJ, _nfe_access_key


@tagged("post_install", "-at_install")
class TestPurchaseUserDfeOpen(TransactionCase):
    """A purchase user must open the order that shows the supplier DF-e."""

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
        cls.purchase_user = new_test_user(
            cls.env,
            login="l10n_br_purchase_dfe_open_user",
            groups="purchase.group_purchase_user",
            company_id=cls.company.id,
        )

    def _purchase_env(self):
        return self.env(
            user=self.purchase_user,
            context=dict(
                self.env.context,
                allowed_company_ids=self.company.ids,
            ),
        )

    def _supplier(self):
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

    def _inbox(self, key, partner, number):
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
                "datas": base64.b64encode(b"<nfe/>"),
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

    def _order(self, partner):
        self.company.purchase_fiscal_operation_id = False
        product = self.env["product.product"].create(
            {
                "name": "Inbox item",
                "purchase_ok": True,
                "type": "consu",
                "standard_price": 1.0,
            }
        )
        return (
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

    def test_purchase_user_can_open_the_order(self):
        self.assertFalse(
            self.purchase_user.has_group("l10n_br_fiscal.group_user"),
            "The purchase user must not receive Fiscal User rights.",
        )
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "99201")
        document = self._inbox(key, supplier, "99201")
        order = self._order(supplier)
        purchase_order = self._purchase_env()["purchase.order"].browse(order.id)
        values = purchase_order.read(
            [
                "name",
                "dfe_candidate_count",
                "dfe_eligible_count",
                "dfe_preselected_number",
            ]
        )[0]
        self.assertEqual(values["name"], order.name)
        self.assertEqual(values["dfe_candidate_count"], 1)
        self.assertEqual(values["dfe_eligible_count"], 1)
        self.assertEqual(values["dfe_preselected_number"], "99201")
        inbox = self._purchase_env()["l10n_br_fiscal_dfe.document"].browse(document.id)
        self.assertEqual(inbox.dfe_ids.document_type_dfe, "complete")
        self.assertFalse(inbox.fiscal_document_id)
        menu = self.env.ref("l10n_br_fiscal_dfe.menu_l10n_br_fiscal_dfe_root")
        visible = self._purchase_env()["ir.ui.menu"]._visible_menu_ids()
        self.assertNotIn(menu.id, visible)
