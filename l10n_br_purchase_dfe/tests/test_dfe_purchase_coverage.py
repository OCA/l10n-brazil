# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
from unittest.mock import patch

from lxml import etree

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import tagged
from odoo.tests.common import TransactionCase
from odoo.tools.misc import mute_logger

from .test_dfe_purchase_order import SUPPLIER_CNPJ, _nfe_access_key


def _nfe_xml_with_items(*items):
    """NF-e fragment whose ``det`` nodes carry the given xPed pairs."""
    dets = []
    for index, (xped, item) in enumerate(items, start=1):
        dets.append(
            f'<det nItem="{index}"><prod>'
            f"<xPed>{xped}</xPed><nItemPed>{item}</nItemPed>"
            f"</prod></det>"
        )
    return (
        '<?xml version="1.0"?><nfeProc><NFe><infNFe>'
        + "".join(dets)
        + "</infNFe></NFe></nfeProc>"
    ).encode()


def _nfse_xml_with_complement(xped, item):
    """NFS-e fragment whose service complement cites one purchase item."""
    return (
        '<?xml version="1.0"?><NFSe><infNFSe><DPS><infDPS><serv>'
        f"<infoCompl><xPed>{xped}</xPed><nItemPed>{item}</nItemPed></infoCompl>"
        "</serv></infDPS></DPS></infNFSe></NFSe>"
    ).encode()


@tagged("post_install", "-at_install")
class TestDfePurchaseCoverage(TransactionCase):
    """Cover the link, fill and import branches left out of the happy path."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.company
        if cls.company.country_id.code != "BR":
            cls.company.country_id = cls.env.ref("base.br")
        cls.product = cls.env["product.product"].create(
            {
                "name": "Coverage inbox item",
                "purchase_ok": True,
                "type": "consu",
                "standard_price": 1.0,
            }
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

    def _inbox(self, key, partner, number, state="1", content=b"<nfe/>"):
        document = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": key,
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": state,
                "document_number": number,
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

    def _purchase_line(self, product, price=80.0, xped=None, item=None, qty=1.0):
        values = {
            "product_id": product.id,
            "name": product.display_name,
            "product_qty": qty,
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

    def _preview(self, document, order, lines, partner=None):
        return self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": document.id,
                "purchase_order_id": order.id if order else False,
                "partner_id": (partner or order.partner_id).id,
                "fiscal_operation_id": False,
                "line_ids": [Command.create(line) for line in lines],
            }
        )

    def _preview_line(
        self, product, name=None, quantity=1.0, price=15.0, purchase_line=None
    ):
        return {
            "product_id": product.id if product else False,
            "name": name or (product.display_name if product else "Item"),
            "quantity": quantity,
            "uom_id": product.uom_po_id.id if product else False,
            "price_unit": price,
            "purchase_line_id": purchase_line.id if purchase_line else False,
        }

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

    def _product_line(self, name, product_type="consu"):
        return self.env["product.product"].create(
            {
                "name": name,
                "purchase_ok": True,
                "type": product_type,
            }
        )

    def test_link_block_reasons_cover_the_refused_states(self):
        supplier = self._supplier()
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92201"),
            supplier,
            "92201",
        )
        self.assertIn(
            "Open the purchase order",
            document.with_context(lang="en_US")._get_dfe_link_block_reason(),
        )
        self.assertFalse(document._dfe_amount_mismatch_reason(False))
        order.button_cancel()
        self.assertIn(
            "cancelled purchase order",
            document.with_context(lang="en_US")._get_dfe_link_block_reason(order),
        )
        draft = self._purchase_order(supplier, [self._purchase_line(self.product)])
        document.document_state = "3"
        self.assertIn(
            "cancelled at the source",
            document.with_context(lang="en_US")._get_dfe_link_block_reason(draft),
        )
        document.document_state = "2"
        self.assertIn(
            "denied at the source",
            document.with_context(lang="en_US")._get_dfe_link_block_reason(draft),
        )
        document.document_state = "9"
        self.assertIn(
            "authorized",
            document.with_context(lang="en_US")._get_dfe_link_block_reason(draft),
        )
        document.document_state = "1"
        draft.action_link_dfe(document)
        self.assertIn(
            "already linked to this purchase order",
            document.with_context(lang="en_US")._get_dfe_link_block_reason(draft),
        )
        other = self._purchase_order(supplier, [self._purchase_line(self.product)])
        self.assertIn(
            "already linked",
            document.with_context(lang="en_US")._get_dfe_link_block_reason(other),
        )

    def test_link_refuses_a_rejected_or_posted_document(self):
        supplier = self._supplier()
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        rejected = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92202"),
            supplier,
            "92202",
        )
        if "manifestation_status" in rejected._fields:
            self.env["l10n_br_nfe.md_event"].create(
                {
                    "access_key": rejected.access_key,
                    "event_type": "desconhecido",
                    "state": "done",
                    "company_id": self.company.id,
                }
            )
            rejected.invalidate_recordset()
            self.assertIn(
                "rejected",
                rejected.with_context(lang="en_US")._get_dfe_link_block_reason(order),
            )
        posted_key = _nfe_access_key(SUPPLIER_CNPJ, "92203")
        posted = self._inbox(posted_key, supplier, "92203")
        fiscal = self._fiscal_document(
            posted_key,
            supplier,
            "92203",
            [
                {
                    "product_id": self.product.id,
                    "name": "Posted coverage",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        if hasattr(fiscal, "dfe_utilization_from_bills"):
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
                                "name": "Posted coverage",
                                "quantity": 1.0,
                                "price_unit": 80.0,
                            }
                        )
                    ],
                }
            )
            self.env.cr.execute(
                "UPDATE account_move SET state = 'posted' WHERE id = %s",
                (move.id,),
            )
            move.invalidate_recordset()
            posted.invalidate_recordset(["fiscal_document_id"])
            self.assertIn(
                "posted",
                posted.with_context(lang="en_US")._get_dfe_link_block_reason(order),
            )

    def test_amount_mismatch_accepts_the_unique_product_lines(self):
        supplier = self._supplier()
        other = self._product_line("Coverage second item")
        key = _nfe_access_key(SUPPLIER_CNPJ, "92204")
        document = self._inbox(key, supplier, "92204")
        document.document_amount = 80.0
        self._fiscal_document(
            key,
            supplier,
            "92204",
            [
                {
                    "product_id": self.product.id,
                    "name": "Matched amount",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        document.invalidate_recordset(["fiscal_document_id"])
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, price=80.0),
                self._purchase_line(other, price=20.0),
            ],
        )
        self.assertEqual(document._dfe_preview_products(), self.product)
        self.assertFalse(
            document.with_context(lang="en_US")._dfe_amount_mismatch_reason(order)
        )
        document.document_amount = 50.0
        self.assertIn(
            "differs",
            document.with_context(lang="en_US")._dfe_amount_mismatch_reason(order),
        )

    def test_candidate_actions_need_the_open_purchase_order(self):
        supplier = self._supplier()
        key = _nfe_access_key(SUPPLIER_CNPJ, "92205")
        document = self._inbox(key, supplier, "92205")
        self._fiscal_document(
            key,
            supplier,
            "92205",
            [
                {
                    "product_id": self.product.id,
                    "name": "Fill from list",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        document.invalidate_recordset(["fiscal_document_id"])
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        with self.assertRaisesRegex(UserError, "Open the purchase order to link"):
            document.with_context(lang="en_US").action_link_dfe_for_purchase()
        with self.assertRaisesRegex(UserError, "Open the purchase order to unlink"):
            document.with_context(lang="en_US").action_unlink_dfe_for_purchase()
        with self.assertRaisesRegex(UserError, "Open the purchase order to fill"):
            document.with_context(lang="en_US").action_fill_purchase_order_from_dfe()
        with self.assertRaisesRegex(UserError, "Open the purchase order to import"):
            document.with_context(lang="en_US").action_import_vendor_bill_for_purchase()
        with patch.object(
            type(document),
            "make_pdf",
            return_value={"type": "ir.actions.act_window"},
        ):
            action = document.action_preview_pdf_for_purchase()
            self.assertEqual(action["type"], "ir.actions.act_window")
            listed = document.with_context(
                purchase_order_id=order.id
            ).action_preview_pdf_for_purchase()
            self.assertEqual(listed["type"], "ir.actions.act_window")
        action = document.with_context(
            purchase_order_id=order.id
        ).action_fill_purchase_order_from_dfe()
        self.assertEqual(action["res_model"], "l10n_br_fiscal_dfe.purchase.wizard")
        document.with_context(purchase_order_id=order.id).action_link_dfe_for_purchase()
        unlink = document.with_context(
            purchase_order_id=order.id
        ).action_unlink_dfe_for_purchase()
        self.assertEqual(unlink["tag"], "soft_reload")
        self.assertFalse(order.dfe_document_ids)

    def test_link_and_unlink_refuse_the_guard_rails(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92206"),
            supplier,
            "92206",
        )
        extra = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92207"),
            supplier,
            "92207",
        )
        cancelled = self._purchase_order(supplier, [self._purchase_line(self.product)])
        cancelled.button_cancel()
        with self.assertRaisesRegex(
            UserError, "cancelled purchase order cannot be linked"
        ):
            cancelled.with_context(lang="en_US").action_link_dfe(document)
        with self.assertRaisesRegex(UserError, "Choose a DF-e document to link"):
            cancelled.with_context(lang="en_US").action_link_preselected_dfe()
        with self.assertRaisesRegex(
            UserError, "Open the DF-e document to link this purchase order"
        ):
            cancelled.with_context(lang="en_US").action_link_dfe_document()
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        with self.assertRaisesRegex(
            UserError, "This purchase order is not referenced by the DF-e"
        ):
            order.with_context(
                lang="en_US", link_dfe_document_id=document.id
            ).action_link_dfe_document()
        order.action_link_dfe(document)
        order.action_link_dfe(extra)
        with self.assertRaisesRegex(UserError, "Choose the DF-e to unlink"):
            order.with_context(lang="en_US").action_unlink_dfe()
        stranger = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92209"),
            supplier,
            "92209",
        )
        with self.assertRaisesRegex(UserError, "not linked"):
            order.with_context(lang="en_US").action_unlink_dfe(stranger)
        cancelled_linked = self._purchase_order(
            supplier, [self._purchase_line(self.product)]
        )
        leftover = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92210"),
            supplier,
            "92210",
        )
        cancelled_linked.action_link_dfe(leftover)
        cancelled_linked.button_cancel()
        with self.assertRaisesRegex(UserError, "cannot unlink"):
            cancelled_linked.with_context(lang="en_US").action_unlink_dfe()

    def test_fill_refuses_the_order_and_document_guards(self):
        supplier = self._supplier()
        other = self.env["res.partner"].create(
            {"name": "Coverage other supplier", "is_company": True}
        )
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92208"),
            supplier,
            "92208",
        )
        incomplete = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": _nfe_access_key(SUPPLIER_CNPJ, "92218"),
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "document_number": "92218",
                "partner_id": supplier.id,
            }
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92229"),
            supplier,
            "92229",
        )
        order.invalidate_recordset(["dfe_preselected_id", "dfe_candidate_ids"])
        with self.assertRaisesRegex(UserError, "Choose a DF-e document to fill"):
            order.with_context(lang="en_US").action_fill_preselected_dfe()
        with self.assertRaisesRegex(UserError, "Choose a DF-e document to fill"):
            order.with_context(lang="en_US").action_fill_linked_dfe()
        order.action_link_dfe(document)
        extra_fill = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92231"),
            supplier,
            "92231",
        )
        order.action_link_dfe(extra_fill)
        with self.assertRaisesRegex(UserError, "Choose a DF-e document to fill"):
            order.with_context(lang="en_US").action_fill_linked_dfe()
        with self.assertRaisesRegex(UserError, "completed"):
            order.with_context(lang="en_US").action_fill_dfe(incomplete)
        foreign = self._purchase_order(other, [self._purchase_line(self.product)])
        with self.assertRaisesRegex(UserError, "does not belong"):
            foreign.with_context(lang="en_US").action_fill_dfe(document)
        confirmed = self._purchase_order(
            supplier, [self._purchase_line(self.product)], confirm=True
        )
        with self.assertRaisesRegex(UserError, "still a draft"):
            confirmed.with_context(lang="en_US").action_fill_dfe(document)
        blocked = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92211"),
            supplier,
            "92211",
            state="2",
        )
        with self.assertRaisesRegex(UserError, "denied"):
            order.with_context(lang="en_US").action_fill_dfe(blocked)
        with self.assertRaisesRegex(
            UserError, "Choose a DF-e document to import the vendor bill"
        ):
            order.with_context(lang="en_US").action_import_preselected_dfe_bill()
        with self.assertRaisesRegex(UserError, "Confirm the purchase order"):
            order.with_context(lang="en_US").action_import_dfe_bill(document)

    def test_xml_item_refs_read_nfe_nfse_and_invalid_files(self):
        supplier = self._supplier()
        nfe = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92212"),
            supplier,
            "92212",
            content=_nfe_xml_with_items(("PO-XML", "1"), ("PO-XML", "2")),
        )
        self.assertEqual(
            nfe._dfe_item_refs(),
            [("PO-XML", "1"), ("PO-XML", "2")],
        )
        self.assertEqual(nfe._xped_values(), ["PO-XML"])
        fallback = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92213"),
            supplier,
            "92213",
            content=(
                b'<?xml version="1.0"?><nfeProc><NFe><infNFe>'
                b'<det nItem="1"><prod><xPed>PO-ALT</xPed>'
                b"<xItemPed>7</xItemPed></prod></det>"
                b"</infNFe></NFe></nfeProc>"
            ),
        )
        self.assertEqual(fallback._dfe_item_refs(), [("PO-ALT", "7")])
        nfse = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92214"),
            supplier,
            "92214",
            content=_nfse_xml_with_complement("PO-NFSE", "3"),
        )
        self.assertEqual(nfse._dfe_item_refs(), [("PO-NFSE", "3")])
        invalid = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92215"),
            supplier,
            "92215",
            content=b"not-xml",
        )
        self.assertEqual(invalid._dfe_item_refs(), [])
        self.assertEqual(invalid._xped_values(), [])
        empty = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92216"),
            supplier,
            "92216",
        )
        empty.dfe_ids.attachment_id.datas = False
        self.assertEqual(empty._dfe_item_refs(), [])
        self.assertEqual(empty._xped_values(), [])
        bare = self.env["l10n_br_fiscal_dfe.document"].create(
            {
                "access_key": _nfe_access_key(SUPPLIER_CNPJ, "92217"),
                "company_id": self.company.id,
                "fiscal_type": "nfe",
                "document_state": "1",
                "document_number": "92217",
                "partner_id": supplier.id,
            }
        )
        self.assertEqual(bare._dfe_item_refs(), [])
        self.assertEqual(bare._xped_values(), [])
        self.assertFalse(bare._dfe_preview_products())
        self.assertFalse(bare._purchase_orders_cited_by_xml())
        node = etree.fromstring(b"<prod><xPed>PO-NODE</xPed></prod>")
        self.assertEqual(nfe._xml_child_text(node, "xPed"), "PO-NODE")
        self.assertEqual(nfe._xml_child_text(node, "nItemPed"), "")
        no_det = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92227"),
            supplier,
            "92227",
            content=b'<?xml version="1.0"?><nfeProc><NFe><infNFe/></NFe></nfeProc>',
        )
        self.assertEqual(no_det._dfe_item_refs(), [])

    def test_fill_preview_matches_xped_and_lists_the_allowed_lines(self):
        supplier = self._supplier()
        other = self._product_line("Coverage xPed item")
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92219"),
            supplier,
            "92219",
            content=_nfe_xml_with_items(("PO-FILL", "2")),
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product, xped="PO-FILL", item="1"),
                self._purchase_line(other, price=50.0, xped="PO-FILL", item="2"),
            ],
        )
        wizard = self._preview(
            document,
            order,
            [self._preview_line(other, name="XML second")],
        )
        self.assertFalse(wizard.replace_order_lines)
        self.assertEqual(wizard.line_ids.allowed_purchase_line_ids, order.order_line)
        wizard._apply_unique_order_line(order)
        self.assertFalse(wizard.line_ids.purchase_line_id)
        wizard._apply_xped_order_lines(order)
        referenced = order.order_line.filtered(
            lambda line: line.partner_order_line == "2"
        )
        self.assertEqual(wizard.line_ids.purchase_line_id, referenced)
        wizard.line_ids._onchange_product_id()
        unmatched = self._preview(
            document,
            order,
            [self._preview_line(self.product, name="No pair")],
        )
        self.assertIn(
            "Choose the purchase order line",
            unmatched.with_context(lang="en_US").warning,
        )
        self.assertFalse(unmatched._matched_purchase_lines())
        lonely = self.env["l10n_br_fiscal_dfe.purchase.wizard"].create(
            {
                "dfe_document_id": document.id,
                "partner_id": supplier.id,
                "line_ids": [Command.create(self._preview_line(self.product))],
            }
        )
        self.assertFalse(lonely.line_ids.allowed_purchase_line_ids)
        self.assertFalse(lonely._matched_purchase_lines())
        lonely.partner_id = False
        self.assertIn(
            "Match the supplier",
            lonely.with_context(lang="en_US").warning,
        )
        missing = self._preview(
            document,
            order,
            [self._preview_line(False, name="Unmapped XML")],
        )
        self.assertIn("Map a product", missing.with_context(lang="en_US").warning)

    def test_fill_refuses_invalid_preview_choices(self):
        supplier = self._supplier()
        other_partner = self.env["res.partner"].create(
            {"name": "Coverage fill supplier", "is_company": True}
        )
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92220"),
            supplier,
            "92220",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        confirmed = self._purchase_order(
            supplier, [self._purchase_line(self.product)], confirm=True
        )
        wizard = self._preview(document, confirmed, [self._preview_line(self.product)])
        with self.assertRaisesRegex(UserError, "still a draft"):
            wizard.with_context(lang="en_US").action_confirm()
        mismatch = self._preview(document, order, [self._preview_line(self.product)])
        mismatch.partner_id = other_partner
        with self.assertRaisesRegex(UserError, "supplier must match"):
            mismatch.with_context(lang="en_US").action_confirm()
        foreign_order = self._purchase_order(
            supplier, [self._purchase_line(self.product)]
        )
        foreign = self._preview(
            document,
            order,
            [self._preview_line(self.product, purchase_line=foreign_order.order_line)],
        )
        with self.assertRaisesRegex(UserError, "must belong to this order"):
            foreign.with_context(lang="en_US").action_confirm()
        second = self._product_line("Coverage duplicate line")
        two_lines = self._purchase_order(
            supplier,
            [
                self._purchase_line(self.product),
                self._purchase_line(second),
            ],
        )
        duplicate = self._preview(
            document,
            two_lines,
            [
                self._preview_line(self.product, purchase_line=two_lines.order_line[0]),
                self._preview_line(second, purchase_line=two_lines.order_line[0]),
            ],
        )
        duplicate._apply_unique_product_lines(two_lines)
        duplicate._check_purchase_line_choices(two_lines)
        self.assertEqual(
            duplicate.line_ids.mapped("purchase_line_id"),
            two_lines.order_line[0],
        )
        denied = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92221"),
            supplier,
            "92221",
            state="2",
        )
        blocked = self._preview(denied, order, [self._preview_line(self.product)])
        with self.assertRaisesRegex(UserError, "denied"):
            blocked.with_context(lang="en_US").action_confirm()
        unmapped = self._preview(
            document, order, [self._preview_line(False, name="Unmapped fill")]
        )
        with self.assertRaisesRegex(UserError, "Map a product"):
            unmapped.with_context(lang="en_US").action_confirm()

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_replaces_an_empty_draft_and_adds_an_unmatched_line(self):
        supplier = self._supplier()
        extra = self._product_line("Coverage added item")
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92222"),
            supplier,
            "92222",
        )
        second = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92230"),
            supplier,
            "92230",
        )
        empty = self._purchase_order(supplier, [])
        replacement = self._preview(
            document,
            empty,
            [self._preview_line(self.product, name="Replaced XML", price=22.0)],
        )
        replacement.action_confirm()
        self.assertEqual(empty.order_line.product_id, self.product)
        self.assertEqual(empty.order_line.name, "Replaced XML")
        self.assertEqual(empty.order_line.price_unit, 22.0)
        self.assertEqual(empty.dfe_document_id, document)
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        order.partner_ref = "KEEP-REF"
        order.origin = "KEEP-ORIGIN"
        wizard = self._preview(
            second,
            order,
            [
                self._preview_line(
                    self.product,
                    name="Updated first",
                    purchase_line=order.order_line,
                ),
                self._preview_line(extra, name="Added XML", price=18.0),
            ],
        )
        wizard.action_confirm()
        self.assertEqual(len(order.order_line), 2)
        self.assertEqual(order.partner_ref, "KEEP-REF")
        self.assertEqual(order.origin, "KEEP-ORIGIN")
        added = order.order_line.filtered(lambda line: line.product_id == extra)
        self.assertEqual(added.name, "Added XML")
        self.assertEqual(added.price_unit, 18.0)
        unique = self._preview(
            second,
            order,
            [self._preview_line(self.product, name="Guessed unique")],
        )
        unique.action_confirm()
        guessed = order.order_line.filtered(
            lambda line: line.product_id == self.product
        )
        self.assertEqual(guessed.name, "Guessed unique")

    @mute_logger("odoo.addons.l10n_br_fiscal.wizards.document_import_wizard")
    def test_fill_keeps_analytic_and_discount_on_the_matched_line(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92223"),
            supplier,
            "92223",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        line = order.order_line
        plan = self.env["account.analytic.plan"].create({"name": "Coverage fill"})
        analytic = self.env["account.analytic.account"].create(
            {
                "name": "Coverage fill",
                "plan_id": plan.id,
                "company_id": self.company.id,
            }
        )
        line.analytic_distribution = {str(analytic.id): 100}
        line.discount = 10.0
        wizard = self._preview(
            document,
            order,
            [
                self._preview_line(
                    self.product,
                    name="Kept analytic",
                    purchase_line=line,
                )
            ],
        )
        wizard.action_confirm()
        self.assertEqual(line.analytic_distribution, {str(analytic.id): 100})
        self.assertEqual(line.discount, 10.0)
        self.assertEqual(line.name, "Kept analytic")

    def test_fill_skips_a_service_allocation_without_quantity(self):
        supplier = self._supplier()
        first = self._product_line("Coverage service A", "service")
        second = self._product_line("Coverage service B", "service")
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92224"),
            supplier,
            "92224",
        )
        order = self._purchase_order(
            supplier,
            [
                self._purchase_line(first, price=10.0),
                self._purchase_line(second, price=10.0),
            ],
        )
        order.order_line.product_qty = 0.0
        wizard = self._preview(
            document,
            order,
            [self._preview_line(first, name="Service XML", price=20.0)],
        )
        wizard._apply_service_allocation(order)
        self.assertEqual(len(wizard.line_ids), 1)
        mismatch = self._purchase_order(
            supplier,
            [
                self._purchase_line(first, price=10.0),
                self._purchase_line(second, price=10.0),
            ],
        )
        other = self._preview(
            document,
            mismatch,
            [self._preview_line(first, name="Service XML", price=99.0)],
        )
        other._apply_service_allocation(mismatch)
        self.assertEqual(len(other.line_ids), 1)

    def test_purchase_order_helpers_cover_the_remaining_branches(self):
        supplier = self._supplier()
        document = self._inbox(
            _nfe_access_key(SUPPLIER_CNPJ, "92225"),
            supplier,
            "92225",
        )
        order = self._purchase_order(supplier, [self._purchase_line(self.product)])
        order.dfe_document_id = document
        self.assertEqual(order.dfe_document_ids, document)
        order.dfe_document_id = False
        self.assertFalse(order.dfe_document_ids)
        order.dfe_document_ids = document
        self.assertIn("92225", order.dfe_document_display)
        document.fiscal_type = False
        document.document_number = False
        order.invalidate_recordset(["dfe_document_display"])
        self.assertFalse(order.dfe_document_display)
        self.assertFalse(order._dfe_open_vendor_bills(document))
        self.assertFalse(order._dfe_document_for_fiscal(False))
        order._apply_dfe_purchase_products(False)
        order._split_dfe_service_allocation(False)
        line = order.order_line
        line.product_qty = 0.0
        self.assertEqual(order._dfe_allocation_price(line), line.price_unit)
        fiscal = self._fiscal_document(
            document.access_key,
            supplier,
            "92225",
            [
                {
                    "product_id": self.product.id,
                    "name": "Snapshot",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        snapshot = order._dfe_allocation_snapshot(fiscal.fiscal_line_ids)
        self.assertIsInstance(snapshot, dict)
        amounts = order._dfe_allocation_amounts(
            {"price_unit": 10.0}, {}, 0.5, remainder=False
        )
        self.assertEqual(amounts["price_unit"], 5.0)
        remainder = order._dfe_allocation_amounts(
            {"price_unit": 10.0}, {"price_unit": 5.0}, 0.5, remainder=True
        )
        self.assertEqual(remainder["price_unit"], 5.0)
        other_fiscal = self._fiscal_document(
            _nfe_access_key(SUPPLIER_CNPJ, "92228"),
            supplier,
            "92228",
            [
                {
                    "product_id": self.product.id,
                    "name": "Other key",
                    "quantity": 1.0,
                    "price_unit": 80.0,
                }
            ],
        )
        order._apply_generated_dfe_item_refs(False)
        order.dfe_document_ids = document
        order._apply_generated_dfe_item_refs(other_fiscal, document)
        self.assertFalse(order._dfe_document_for_fiscal(other_fiscal))
        self.assertEqual(order._dfe_document_for_fiscal(fiscal), document)
        with patch.object(
            type(document),
            "make_pdf",
            return_value={"type": "ir.actions.act_window"},
        ):
            action = order._preview_dfe_pdf(document)
        self.assertEqual(action["type"], "ir.actions.act_window")
        order.invalidate_recordset(["dfe_candidate_ids"])
        self.assertTrue(order.action_view_dfe_candidates())

    def test_import_rewrites_the_bill_product_from_the_purchase_line(self):
        supplier = self._supplier()
        default = self._product_line("Coverage default service", "service")
        chosen = self._product_line("Coverage chosen service", "service")
        order = self._purchase_order(
            supplier, [self._purchase_line(chosen, price=40.0)]
        )
        move = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": default.id,
                            "name": "XML service",
                            "quantity": 1.0,
                            "price_unit": 40.0,
                        }
                    )
                ],
            }
        )
        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {"company_id": self.company.id}
        )
        wizard._link_single_open_service_line(move, order)
        invoice_line = move.invoice_line_ids.filtered(
            lambda line: line.display_type not in ("line_section", "line_note")
        )
        self.assertEqual(invoice_line.product_id, chosen)
        self.assertEqual(invoice_line.purchase_line_id, order.order_line)
        self.assertEqual(invoice_line.name, "XML service")
        self.assertEqual(invoice_line.price_unit, 40.0)
        order._apply_dfe_purchase_products(move)
        self.assertEqual(invoice_line.product_id, chosen)
        two_lines = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": supplier.id,
                "company_id": self.company.id,
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": default.id,
                            "name": "First XML",
                            "quantity": 1.0,
                            "price_unit": 20.0,
                        }
                    ),
                    Command.create(
                        {
                            "product_id": default.id,
                            "name": "Second XML",
                            "quantity": 1.0,
                            "price_unit": 20.0,
                        }
                    ),
                ],
            }
        )
        wizard._link_single_open_service_line(two_lines, order)
        self.assertFalse(two_lines.invoice_line_ids.purchase_line_id)
        self.assertFalse(wizard._link_purchase_order_lines(False, False))
        self.assertEqual(wizard._percent_amount(None), 0.0)
        self.assertEqual(wizard._percent_amount("1,5"), 1.5)
        self.assertEqual(wizard._percent_amount("bad"), 0.0)
        self.assertFalse(wizard._dfe_purchase_line_taxes())
