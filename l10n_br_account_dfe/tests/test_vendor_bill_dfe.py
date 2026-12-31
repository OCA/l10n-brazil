# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
from unittest.mock import patch

from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase, tagged
from odoo.tools import file_open
from odoo.tools.misc import mute_logger

SUPPLIER_CNPJ = "59594315000157"
FIXTURE_KEY = "35200159594315000157550010000000012062777161"


def _nfe_access_key(cnpj, number, random_code="00000001"):
    """44-digit NF-e key whose check digit matches the first 43 digits."""
    body = f"352001{cnpj}55001{int(number):09d}2{random_code}"
    weights = [2, 3, 4, 5, 6, 7, 8, 9]
    total = 0
    for index, digit in enumerate(reversed(body)):
        total += int(digit) * weights[index % 8]
    rest = total % 11
    check = 0 if rest < 2 else 11 - rest
    return body + str(check)


@tagged("post_install", "-at_install")
class TestVendorBillDfe(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.document_type = cls.env.ref("l10n_br_fiscal.document_55")
        cls.partner = cls._supplier()
        cls.product = cls.env["product.product"].create(
            {
                "name": "Inbox item",
                "purchase_ok": True,
                "type": "consu",
                "default_code": "E-COM11",
            }
        )

    @classmethod
    def _supplier(cls):
        partner = cls.env["res.partner"].search(
            [("cnpj_cpf_stripped", "=", SUPPLIER_CNPJ)],
            limit=1,
        )
        if partner:
            return partner
        return cls.env["res.partner"].create(
            {
                "name": "DF-e Supplier",
                "vat": "59.594.315/0001-57",
                "country_id": cls.env.ref("base.br").id,
                "is_company": True,
            }
        )

    def _bill(self, number=False, serie="1", price=140.0):
        values = {
            "move_type": "in_invoice",
            "partner_id": self.partner.id,
            "company_id": self.company.id,
            "document_type_id": self.document_type.id,
            "invoice_line_ids": [
                (
                    0,
                    0,
                    {
                        "product_id": self.product.id,
                        "quantity": 1.0,
                        "price_unit": price,
                        "name": self.product.display_name,
                    },
                )
            ],
        }
        if number:
            values["document_number"] = number
            values["document_serie"] = serie
        return (
            self.env["account.move"]
            .with_company(self.company)
            .with_context(create_from_account=True, allow_fiscal_access=True)
            .create(values)
        )

    def _inbox(self, key, number, state="1", content=b"<nfe/>", partner=None):
        document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": state,
                "document_number": number,
                "serie": "1",
                "document_amount": 140.0,
            }
        )
        partner = partner or self.partner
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

    def _nfe_xml(self, number):
        key = _nfe_access_key(SUPPLIER_CNPJ, number)
        with file_open(
            f"l10n_br_nfe/tests/nfe/v4_00/leiauteNFe/NFe{FIXTURE_KEY}.xml",
            "rb",
        ) as handle:
            xml = handle.read()
        xml = xml.replace(FIXTURE_KEY.encode(), key.encode())
        xml = xml.replace(b"<cDV>1</cDV>", f"<cDV>{key[-1]}</cDV>".encode())
        xml = xml.replace(b"<nNF>1</nNF>", f"<nNF>{int(number)}</nNF>".encode())
        return key, xml

    def test_the_draft_bill_lists_the_supplier_document(self):
        bill = self._bill()
        document = self._inbox(_nfe_access_key(SUPPLIER_CNPJ, "98101"), "98101")
        self.assertIn(document, bill.dfe_candidate_ids)
        self.assertEqual(bill.dfe_preselected_id, document)
        self.assertEqual(bill.dfe_eligible_count, 1)
        self.assertEqual(bill.dfe_preselected_serie, document.serie)
        self.assertEqual(bill.dfe_preselected_number, "98101")

    def test_the_bill_number_preselects_the_matching_document(self):
        bill = self._bill(number="98102", serie="1")
        matching = self._inbox(_nfe_access_key(SUPPLIER_CNPJ, "98102"), "98102")
        other = self._inbox(_nfe_access_key(SUPPLIER_CNPJ, "98103"), "98103")
        self.assertEqual(bill.dfe_candidate_ids, matching | other)
        self.assertEqual(bill.dfe_preselected_id, matching)
        self.assertEqual(bill.dfe_eligible_count, 2)

    def test_several_documents_without_a_number_require_a_choice(self):
        bill = self._bill()
        first = self._inbox(_nfe_access_key(SUPPLIER_CNPJ, "98104"), "98104")
        second = self._inbox(_nfe_access_key(SUPPLIER_CNPJ, "98105"), "98105")
        self.assertEqual(bill.dfe_candidate_ids, first | second)
        self.assertFalse(bill.dfe_preselected_id)
        self.assertEqual(bill.dfe_eligible_count, 2)
        with self.assertRaises(UserError):
            bill.action_import_preselected_dfe_document()

    def test_opening_the_candidate_list_changes_nothing(self):
        bill = self._bill()
        document = self._inbox(_nfe_access_key(SUPPLIER_CNPJ, "98106"), "98106")
        action = bill.action_view_dfe_candidates()
        self.assertEqual(action["res_model"], "l10n_br_fiscal_dfe.document")
        self.assertEqual(action["context"]["dfe_account_move_id"], bill.id)
        self.assertEqual(action["context"]["dialog_size"], "extra-large")
        self.assertFalse(bill.imported_document)
        self.assertFalse(document.fiscal_document_id)
        candidates = self.env.ref(
            "l10n_br_account_dfe.l10n_br_fiscal_dfe_document_move_candidate_list"
        )
        candidate_arch = document.get_view(candidates.id, view_type="list")["arch"]
        self.assertIn('name="serie"', candidate_arch)
        self.assertIn('name="action_preview_pdf_for_move"', candidate_arch)
        self.assertIn("Import DF-e", candidate_arch)
        form = bill.get_view(view_type="form")
        self.assertIn("action_pdf_preselected_dfe_document", form["arch"])
        self.assertIn("dfe_preselected_serie", form["arch"])

    def test_the_unique_banner_opens_the_preselected_pdf(self):
        bill = self._bill()
        document = self._inbox(_nfe_access_key(SUPPLIER_CNPJ, "98116"), "98116")
        self.assertEqual(bill.dfe_preselected_id, document)
        with patch.object(
            type(document),
            "make_pdf",
            return_value={
                "type": "ir.actions.act_url",
                "url": "/web/content/1?download=true",
            },
        ):
            action = bill.action_pdf_preselected_dfe_document()
            list_action = document.with_context(
                dfe_account_move_id=bill.id
            ).action_preview_pdf_for_move()
        self.assertEqual(action["url"], "/web/content/1?download=false")
        self.assertEqual(action["target"], "new")
        self.assertEqual(list_action["url"], "/web/content/1?download=false")
        self.assertEqual(list_action["target"], "new")
        self._inbox(_nfe_access_key(SUPPLIER_CNPJ, "98117"), "98117")
        bill.invalidate_recordset(["dfe_candidate_ids", "dfe_preselected_id"])
        self.assertFalse(bill.dfe_preselected_id)
        with self.assertRaisesRegex(
            UserError, "Choose a DF-e document to open the PDF"
        ):
            bill.with_context(lang="en_US").action_pdf_preselected_dfe_document()

    def test_a_cancelled_document_stays_blocked(self):
        bill = self._bill()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "98107"),
            "98107",
            state="3",
        )
        reason = document.with_context(
            dfe_account_move_id=bill.id
        )._get_dfe_move_block_reason(bill)
        self.assertTrue(reason)
        self.assertFalse(bill.dfe_preselected_id)
        with self.assertRaises(UserError):
            bill.with_context(lang="en_US").action_import_dfe_document(document)

    def test_an_invoice_user_can_read_the_candidates(self):
        bill = self._bill()
        document = self._inbox(_nfe_access_key(SUPPLIER_CNPJ, "98108"), "98108")
        user = self.env["res.users"].create(
            {
                "name": "Bill clerk",
                "login": "bill_clerk_dfe",
                "groups_id": [
                    (
                        6,
                        0,
                        [
                            self.env.ref("base.group_user").id,
                            self.env.ref("account.group_account_invoice").id,
                        ],
                    )
                ],
                "company_id": self.company.id,
                "company_ids": [(6, 0, [self.company.id])],
            }
        )
        bill_as_user = bill.with_user(user).with_company(self.company)
        self.assertIn(document, bill_as_user.dfe_candidate_ids)
        self.assertEqual(bill_as_user.dfe_preselected_id, document)

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_import_completes_the_same_draft_bill(self):
        key, xml = self._nfe_xml("98109")
        document = self._inbox(key, "98109", content=xml)
        bill = self._bill(number="98109", serie="1", price=140.0)
        bill_id = bill.id
        line_id = bill.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        ).id
        bill.action_import_dfe_document(document)
        bill.invalidate_recordset()
        self.assertEqual(bill.id, bill_id)
        self.assertTrue(bill.imported_document)
        self.assertEqual(
            bill.invoice_line_ids.filtered(
                lambda line: line.display_type == "product"
            ).id,
            line_id,
        )
        self.assertEqual((bill.document_key or "").replace(" ", ""), key)
        self.assertEqual(
            self.env["account.move"].search_count(
                [
                    ("move_type", "=", "in_invoice"),
                    ("partner_id", "=", self.partner.id),
                    ("document_number", "=", "98109"),
                    ("company_id", "=", self.company.id),
                ]
            ),
            1,
        )
        self.assertFalse(bill.dfe_candidate_count)
