# Copyright (C) 2026  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import unittest

from odoo import Command
from odoo.tests import TransactionCase, tagged


class FakeXmlLine:
    """The hints a document prints on one of its items.

    The engine reads them through attribute access, so any document layout can
    be passed; this is the minimal shape it needs.
    """

    def __init__(self, xped="", nitemped="", cprod="", ean="", quantity=None):
        self.xPed = xped
        self.nItemPed = nitemped
        self.cProd = cprod
        self.cEANTrib = ean
        self.qCom = quantity


@tagged("post_install", "-at_install")
class ImportMatchTest(TransactionCase):
    """Rules of the match service, without any document layout involved.

    Post-install because the engine reads the purchase/stock models through the
    registry (that is what makes them optional): an at-install run of a module
    loaded before purchase sees a registry without them and would skip.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        if cls.env.get("purchase.order.line") is None:
            raise unittest.SkipTest("purchase is not installed")
        cls.company = cls.env.company
        cls.vendor = cls.env["res.partner"].create({"name": "Supplier"})
        cls.product_a = cls.env["product.product"].create(
            {
                "name": "Product A",
                "type": "consu",
                "is_storable": True,
                "default_code": "AAA",
            }
        )
        cls.product_b = cls.env["product.product"].create(
            {
                "name": "Product B",
                "type": "consu",
                "is_storable": True,
                "default_code": "BBB",
            }
        )
        cls.service = cls.env["l10n_br_fiscal.document.import.match"]

    def _create_order(self, partner_ref, products, section=False):
        lines = []
        if section:
            lines.append(
                Command.create(
                    {
                        "display_type": "line_section",
                        "name": "Section",
                        # purchase.order.line.product_qty has no default and is
                        # NOT NULL: an ORM-created section line has to carry it
                        # like the interface does.
                        "product_qty": 0.0,
                    }
                )
            )
        for product in products:
            lines.append(
                Command.create(
                    {
                        "product_id": product.id,
                        "product_uom_qty": 10.0,
                        "price_unit": 5.0,
                    }
                )
            )
        order = self.env["purchase.order"].create(
            {
                "partner_id": self.vendor.id,
                "partner_ref": partner_ref,
                "order_line": lines,
            }
        )
        order.button_confirm()
        return order

    def _items(self, order):
        return order.order_line.filtered(lambda line: not line.display_type)

    def _create_order_with_lines(self, partner_ref, specs):
        order = self.env["purchase.order"].create(
            {
                "partner_id": self.vendor.id,
                "partner_ref": partner_ref,
                "order_line": [
                    Command.create(
                        {
                            "product_id": product.id,
                            "product_qty": quantity,
                            "price_unit": 5.0,
                        }
                    )
                    for product, quantity in specs
                ],
            }
        )
        order.button_confirm()
        return order

    def test_reference_is_read_on_its_digits(self):
        """The supplier prints the reference its own way, we match the digits."""
        order = self._create_order("ACME/OC/26/40795", self.product_a)
        xml_line = FakeXmlLine(xped="26/40795")
        po_line = self.service.match_po_line(self.company, self.vendor, xml_line)
        self.assertEqual(po_line, self._items(order))

    def test_nitemped_is_a_position_among_the_items(self):
        """A section does not consume a position, so nItemPed 2 is product B."""
        order = self._create_order(
            "ACME/OC/26/40800", self.product_a | self.product_b, section=True
        )
        xml_line = FakeXmlLine(xped="ACME/OC/26/40800", nitemped="2")
        po_line = self.service.match_po_line(self.company, self.vendor, xml_line)
        self.assertEqual(po_line.product_id, self.product_b)
        self.assertEqual(self._items(order)[1], po_line)

    def test_ambiguous_reference_leaves_no_match(self):
        """Two orders with the same reference: the operator decides."""
        self._create_order("ACME/OC/26/40801", self.product_a)
        self._create_order("ACME/OC/26/40801", self.product_a)
        xml_line = FakeXmlLine(xped="ACME/OC/26/40801")
        po_line = self.service.match_po_line(self.company, self.vendor, xml_line)
        self.assertFalse(po_line)

    def test_a_single_candidate_is_preselected(self):
        order = self._create_order("ACME/OC/26/40802", self.product_a)
        candidate = self.service.match_candidate(
            self.company, self.vendor, FakeXmlLine(), self.product_a
        )
        self.assertEqual(len(candidate), 1)
        self.assertEqual(candidate.po_ref, order.name)
        self.assertEqual(candidate.po_line_id, self._items(order).id)

    def test_two_open_lines_are_not_preselected(self):
        """Ambiguity is not guessed: two open lines, no preselection."""
        self._create_order("ACME/OC/26/40803", self.product_a)
        self._create_order("ACME/OC/26/40804", self.product_a)
        candidate = self.service.match_candidate(
            self.company, self.vendor, FakeXmlLine(), self.product_a
        )
        self.assertFalse(candidate)

    def test_a_fully_invoiced_line_stops_competing(self):
        """Nothing left to invoice means the line is not a candidate any more.

        qty_invoiced is computed from the vendor bills, and posting one here
        would drag the fiscal validation of the localization into a test about
        the candidate view. The rule under analysis is the SQL condition
        product_qty > qty_invoiced, so the test writes the column the view
        reads and checks the view itself before checking the service.
        """
        order = self._create_order("ACME/OC/26/40805", self.product_a)
        item = self._items(order)
        # product_qty is computed in cache: flush it first, or the UPDATE below
        # copies the empty column and the line stays open.
        self.env["purchase.order.line"].flush_model(["product_qty", "qty_invoiced"])
        self.env.cr.execute(
            "UPDATE purchase_order_line SET qty_invoiced = product_qty WHERE id = %s",
            [item.id],
        )
        self.env.cr.execute(
            "SELECT count(*) FROM l10n_br_fiscal_document_import_match_candidate"
            " WHERE po_line_id = %s AND source_type = 'po_line'",
            [item.id],
        )
        self.assertEqual(self.env.cr.fetchone()[0], 0)
        # the other source stays: the receipt of that order is still open, and
        # what the supplier ships is not what it invoiced
        candidate = self.service.match_candidate(
            self.company, self.vendor, FakeXmlLine(), self.product_a
        )
        self.assertFalse(
            candidate.filtered(lambda candidate: candidate.source_type == "po_line")
        )

    def test_po_lines_of_reference_serves_another_entry_point(self):
        """The rule is available without the wizard, for the DF-e inbox.

        A module that resolves a received document on its own side asks one
        order at a time which line the reference designates: the spellings the
        supplier prints are accepted, a section does not consume a position,
        and a reference of another order designates nothing here.
        """
        order = self._create_order(
            "ACME/OC/26/40796", [self.product_a, self.product_b], section=True
        )
        items = self._items(order)
        self.assertEqual(len(items), 2)

        # the order name and its partner reference both designate the order
        self.assertEqual(
            self.service.po_lines_of_reference(order, order.name, "2"), items[1]
        )
        self.assertEqual(
            self.service.po_lines_of_reference(order, order.partner_ref, "1"), items[0]
        )
        # the supplier prints the buyer reference without its prefix
        self.assertEqual(
            self.service.po_lines_of_reference(order, "26/40796", "2"), items[1]
        )
        # a reference of another order designates no line of this one
        self.assertFalse(self.service.po_lines_of_reference(order, "OTHER/99", "1"))
        # and neither does a position beyond the items
        self.assertFalse(self.service.po_lines_of_reference(order, order.name, "3"))

    def test_order_ending_with_the_same_digits_is_not_matched(self):
        """A reference ending with the same number is another order.

        ``ACME/OC/26/140795`` ends with the digits of ``40795`` while its last
        digit group is ``140795``: it must not designate that order.
        """
        order = self._create_order_with_lines(
            "ACME/OC/26/140795", [(self.product_a, 10.0)]
        )
        self.assertFalse(
            self.service.search_orders_by_reference(self.company, self.vendor, "40795")
        )
        self.assertFalse(self.service.po_lines_of_reference(order, "40795", "1"))
        # a whole trailing group still designates it
        self.assertEqual(
            self.service.po_lines_of_reference(order, "140795", "1"),
            self._items(order),
        )

    def test_quantity_alone_is_only_a_suggestion(self):
        """A unique quantity helps the product mapping but never preselected
        a persistent match source: the operator picks it explicitly."""
        order = self._create_order_with_lines(
            "ACME/OC/26/40810", [(self.product_a, 10.0), (self.product_b, 25.0)]
        )
        xml_line = FakeXmlLine(xped=order.name, nitemped="110349", quantity=25.0)
        # the line is still resolved for the product mapping
        self.assertEqual(
            self.service.match_po_line(self.company, self.vendor, xml_line),
            self._items(order)[1],
        )
        # but the match candidate is not preselected
        self.assertFalse(
            self.service.match_candidate(self.company, self.vendor, xml_line, None)
        )

    def test_small_item_position_does_not_override_the_product(self):
        """A small nItemPed reading like a position (e.g. "2") is not trusted
        when it points at a line carrying another product."""
        order = self._create_order_with_lines(
            "ACME/OC/26/40811", [(self.product_a, 10.0), (self.product_b, 20.0)]
        )
        xml_line = FakeXmlLine(xped=order.name, nitemped="2")
        candidate = self.service.match_candidate(
            self.company, self.vendor, xml_line, self.product_a
        )
        self.assertTrue(candidate)
        self.assertEqual(candidate.po_line_id, self._items(order)[0].id)

    def test_foreign_supplier_code_is_only_a_suggestion(self):
        """The supplier code of another vendor resolves the product/line, but
        stays a suggestion: no persistent match source is preselected."""
        order = self._create_order_with_lines(
            "ACME/OC/26/40812", [(self.product_a, 10.0), (self.product_b, 20.0)]
        )
        other_vendor = self.env["res.partner"].create({"name": "Distributor"})
        self.env["product.supplierinfo"].create(
            {
                "partner_id": other_vendor.id,
                "product_tmpl_id": self.product_b.product_tmpl_id.id,
                "product_id": self.product_b.id,
                "product_code": "DIST-X",
                "price": 10.0,
            }
        )
        xml_line = FakeXmlLine(xped=order.name, nitemped="110349", cprod="DIST-X")
        self.assertEqual(
            self.service.match_po_line(self.company, self.vendor, xml_line, None),
            self._items(order)[1],
        )
        self.assertFalse(
            self.service.match_candidate(
                self.company, self.vendor, xml_line, self.product_b
            )
        )

    def test_candidate_record_rule_is_limited_to_the_user_companies(self):
        """The candidate view exposes supplier, order, receipt and prices: a
        user only sees the candidates of the companies allowed to them."""
        other_company = self.env["res.company"].create(
            {
                "name": "Hidden Candidate Company",
                "currency_id": self.company.currency_id.id,
            }
        )
        order = self.env["purchase.order"].create(
            {
                "partner_id": self.vendor.id,
                "company_id": other_company.id,
                "order_line": [
                    Command.create(
                        {
                            "product_id": self.product_a.id,
                            "product_qty": 10.0,
                            "price_unit": 5.0,
                        }
                    )
                ],
            }
        )
        order.with_company(other_company).button_confirm()
        self._create_order_with_lines("ACME/OC/26/40813", [(self.product_a, 10.0)])
        self.env.flush_all()
        user = self.env["res.users"].create(
            {
                "name": "Candidate Reader",
                "login": "candidate_reader_review",
                "company_id": self.company.id,
                "company_ids": [Command.set([self.company.id])],
                "groups_id": [Command.set([self.env.ref("base.group_user").id])],
            }
        )
        candidates = self.env[
            "l10n_br_fiscal.document.import.match.candidate"
        ].with_user(user)
        self.assertTrue(
            candidates.search(
                [
                    ("company_id", "=", self.company.id),
                    ("partner_id", "=", self.vendor.id),
                ]
            )
        )
        self.assertFalse(candidates.search([("company_id", "=", other_company.id)]))
