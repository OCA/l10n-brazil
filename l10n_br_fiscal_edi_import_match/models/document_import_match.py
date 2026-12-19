# Copyright (C) 2026  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import re

from odoo import api, models

from ..wizards.document_import_wizard_line import (
    is_item_position,
    reference_matches_digits,
)

EVIDENCE_STRONG = "strong"
EVIDENCE_SUGGESTION = "suggestion"


class DocumentImportMatch(models.AbstractModel):
    """Origin engine of an imported document line.

    Everything the import decision needs is a fact about the document and the
    records it points at: the issuer, the company, the product the operator
    resolved and the hints the issuer printed on the line (xPed, nItemPed,
    cProd, quantity). None of it is wizard state, so the engine is a service
    the wizard calls, not a behaviour of the wizard: any other entry point
    (DF-e inbox, access key, zip, integration, a queue worker) gets the same
    answer without a form on the screen.

    The wizard methods keep their names and signatures and delegate here, so
    nothing changes for the existing importers and their tests.
    """

    _name = "l10n_br_fiscal.document.import.match"
    _description = "Origin engine of the imported fiscal document lines"

    @api.model
    def match_candidate(self, company, issuer, xml_product, product=None):
        """Preselect the match source of an imported line.

        Priority:
        1. the purchase order line referenced by the XML hints (xPed /
           nItemPed semantics: (partner order ref, 1-based line position));
        2. when the product is resolved and exactly one LOGICAL candidate
           exists for the (issuer, product) pair — a PO line and its own
           receipt move (move.purchase_line_id) count as one, with the PO line
           kept as representative;
        3. otherwise nothing: the operator picks from the dropdown, or the
           document waits in the queue for that decision.

        ``xml_product`` is the per-line binding object of the specialized
        importer. The layout hints are read through duck-typed attribute
        access, so other document layouts are free to pass any object; a
        simple namespace with the keys below (or an empty stub) works too:
          - xPed / nItemPed: the buyer's PO reference and 1-based line
            position (optional, matched against purchase.order.name /
            partner_ref and the line position);
          - cProd / cEANTrib: fallback product disambiguation keys.
        """
        candidate_model = self.env[
            "l10n_br_fiscal.document.import.match.candidate"
        ].with_company(company)
        # the candidate model is a raw SQL view: it cannot see records the
        # current transaction only has in the ORM cache (e.g. a PO created
        # right before parsing in the tests) — flush first.
        self.env.flush_all()

        po_line, evidence = self._resolve_po_line(company, issuer, xml_product, product)
        if po_line:
            if evidence != EVIDENCE_STRONG:
                # a weak hint (quantity alone, supplier code of another
                # vendor...) is only a suggestion: the candidate stays
                # available in the dropdown for the operator to pick
                return candidate_model.browse()
            if product:
                # the product passed may itself have been resolved through a
                # weak hint: re-check the line without relying on it
                _hint, hint_evidence = self._resolve_po_line(
                    company, issuer, xml_product, None
                )
                if hint_evidence and hint_evidence != EVIDENCE_STRONG:
                    return candidate_model.browse()
            candidate = candidate_model.search(
                [
                    ("source_type", "=", "po_line"),
                    ("id", "=", po_line.id),
                    ("company_id", "=", company.id),
                ]
            )
            if candidate:
                return candidate
        if not product:
            return candidate_model.browse()
        candidates = candidate_model.search(
            [
                ("partner_id", "=", issuer.id),
                ("company_id", "=", company.id),
                ("product_id", "=", product.id),
            ]
        )
        return self._collapse_candidates(candidates)

    @staticmethod
    def _normalize_order_ref(reference):
        """Digits of a buyer order reference, punctuation and prefix dropped.

        Anything that is not a text value counts as "no reference": the field
        is optional, and a caller (or a test double) may hand over something
        that is not a string at all. Raising there would turn a missing
        reference into a crash of the whole import.
        """
        if not isinstance(reference, str):
            return ""
        return re.sub(r"\D", "", reference)

    @api.model
    def search_orders_by_reference(self, company, issuer, xped):
        """Purchase orders of the issuer the reference ``xped`` designates.

        The exact spellings come first: suppliers usually echo either
        ``purchase.order.name`` or the ``partner_ref`` the buyer filled. They
        are not the only ones seen in practice though - the same order is
        printed as ``26/40795`` (the buyer prefix dropped), ``40900`` (the
        sequence alone), ``JMTOC2640979`` (separators dropped) or ``2640884``
        (year and sequence only) - so the reference is compared on its digits
        when the exact search found nothing, keeping the orders whose name or
        partner reference ends with those digits.

        The caller still requires a UNIQUE order carrying the XML item, so a
        loose spelling never decides on its own: it narrows the list, and an
        ambiguous result leaves the match source empty for the operator.
        """
        order_model = self.env["purchase.order"].sudo()
        if not isinstance(xped, str) or not xped.strip():
            # nothing to compare: an empty xPed, or a value that is not text
            return order_model.browse()
        base_domain = [
            ("partner_id", "=", issuer.id),
            ("company_id", "=", company.id),
        ]
        orders = order_model.search(
            base_domain + ["|", ("name", "=", xped), ("partner_ref", "=", xped)]
        )
        if orders:
            return orders
        digits = self._normalize_order_ref(xped)
        if not digits:
            return order_model.browse()
        # the trailing sequence identifies the order in every spelling; asking
        # SQL for it keeps the search bounded instead of walking every order of
        # the supplier
        digits_tail = digits[-5:]
        # the sequence is printed in the order name or in the reference the
        # buyer filled, depending on what the supplier echoed: both are asked
        # for, otherwise an order named P00042 and referenced ACME/OC/26/40795
        # is never reached by the digits of 26/40795
        candidates = order_model.search(
            base_domain
            + [
                "|",
                ("name", "ilike", digits_tail),
                ("partner_ref", "ilike", digits_tail),
            ]
        )
        return candidates.filtered(
            lambda order: reference_matches_digits(order.name, digits)
            or reference_matches_digits(order.partner_ref, digits)
        )

    @api.model
    def match_po_line(self, company, issuer, xml_product, product=None):
        """The purchase.order.line the XML hints designate, if unambiguous.

        On an inbound document, ``xPed`` holds the buyer's purchase order
        reference and ``nItemPed`` the 1-based item position inside that
        order. ``xPed`` is resolved by ``search_orders_by_reference``: the
        exact ``purchase.order.name`` / ``partner_ref`` first, then the
        spellings suppliers actually print (prefix dropped, separators
        dropped, sequence alone). ``nItemPed`` is matched by POSITION:
        ``purchase.order.line.sequence`` defaults to 10 for every line created
        in the interface, so it cannot be used; the accountable lines come
        ordered by ``sequence, id`` (sections and notes excluded, they are not
        items), so the n-th item is ``lines[nItemPed - 1]``.

        The trace of that position on the bill line is positional too, so an
        order reordered after the import shifts it: the line carrying
        nItemPed 2 then designates another order line (see
        ``test_reordered_order_shifts_the_positional_key``). The answer is the
        resolved line, which is why a caller storing the decision should store
        the line, not only its position.

        This returns the best line whatever the evidence, because resolving
        the PRODUCT of an imported line and preselecting a persistent match
        SOURCE have different requirements: ``match_candidate`` only
        preselects on strong identity evidence and leaves weak hints
        (``EVIDENCE_SUGGESTION``: quantity alone, supplier code of another
        vendor) to the operator's explicit choice.

        Soft dependency: returns ``None`` when ``purchase`` is not installed,
        an empty recordset when no line matches.
        """
        line, _evidence = self._resolve_po_line(company, issuer, xml_product, product)
        return line

    @api.model
    def _resolve_po_line(self, company, issuer, xml_product, product=None):
        """Resolve the order line designated by the XML hints and its evidence.

        Returns ``(line, evidence)`` where evidence is ``EVIDENCE_STRONG`` for
        identity evidence (a position corroborated by the product, a product,
        code or issuer supplier-code match, a single-line order) and
        ``EVIDENCE_SUGGESTION`` for heuristics that must not create a
        persistent link on their own.
        """
        pol_model = self.env.get("purchase.order.line")
        if pol_model is None:
            return None, None
        xped = (getattr(xml_product, "xPed", "") or "").strip()
        if not xped:
            return pol_model.browse(), None

        orders = self.search_orders_by_reference(company, issuer, xped)
        if not orders:
            return pol_model.browse(), None
        if len(orders) > 1:
            # xPed is ambiguous: the same reference on several orders (a
            # supplier reusing the buyer reference, or a vendor reference
            # shared by two orders). Keep only the orders actually carrying
            # the XML item and require exactly one, otherwise leave the match
            # source empty for the operator to decide.
            orders = orders.filtered(
                lambda order: self._order_has_xml_item(order, xml_product, product)
            )
            if len(orders) != 1:
                return pol_model.browse(), None
        order = orders

        # Only the accountable lines are items of the document: a section or a
        # note must not consume a position, otherwise every nItemPed after it
        # designates the wrong line (and the same expression is used on the
        # receipt side, so both sides would agree on the wrong line — see
        # PO_LINE_POSITION_SQL in document_import_match_candidate).
        lines = order.order_line.filtered(lambda line: not line.display_type)
        nitemped = (getattr(xml_product, "nItemPed", "") or "").strip()
        if is_item_position(nitemped):
            position = int(nitemped)
            if position <= len(lines):
                positional = lines[position - 1]
                if self._position_confirmed(
                    positional, lines, xml_product, product, issuer
                ):
                    return positional, EVIDENCE_STRONG

        # The nItemPed designates no line of this order (or the positional
        # line is contradicted by the product): either the supplier printed
        # its own item id (110349, 111097, 111392...) or it is missing
        # altogether. Strong identity evidence first, always requiring a
        # unique answer.
        strong = (
            self._match_line_by_product(lines, product)
            or self._match_line_by_code(lines, xml_product)
            or self._match_line_by_supplier_code(lines, xml_product, issuer=issuer)
            or self._match_line_single(lines, product)
        )
        if strong:
            return strong, EVIDENCE_STRONG
        # Weak heuristics stay suggestions: the candidate remains available in
        # the dropdown, but is never preselected nor written on the document.
        suggestion = self._match_line_by_supplier_code(
            lines, xml_product
        ) or self._match_line_by_quantity(lines, xml_product)
        if suggestion:
            return suggestion, EVIDENCE_SUGGESTION
        return lines.browse(), None

    @api.model
    def _position_confirmed(self, positional, lines, xml_product, product, issuer=None):
        """The position is trusted only when the XML product corroborates it.

        A small supplier item id (e.g. "10") reads as a valid 1-based
        position when the order has at least ten lines. The product
        identified by the XML must therefore agree: the explicit product when
        the caller resolved one, or else the product hinted by the XML
        product code / issuer supplier code.
        """
        if product:
            return positional.product_id == product
        hints = self._match_line_by_code(lines, xml_product)
        if not hints and issuer:
            hints = self._match_line_by_supplier_code(lines, xml_product, issuer=issuer)
        if hints and positional not in hints:
            return False
        return True

    @api.model
    def po_lines_of_reference(self, order, xped, item):
        """Purchase order lines of ``order`` the document reference designates.

        Public entry point for the modules that resolve a received document
        against the orders the company already has — the DF-e inbox, an
        integration, a queue worker — instead of reimplementing the
        xPed / nItemPed reading: ``xped`` has to designate ``order`` (its name
        or its partner reference, exact or on the digits the suppliers
        actually print) and ``item`` is the 1-based position of the line among
        the order lines, sections and notes excluded.

        An empty recordset means the reference designates no line here, not
        that the order is wrong: knowing the order is the caller's business.

        Soft dependency on purchase, like the rest of the engine: ``None``
        when it is not installed.
        """
        pol_model = self.env.get("purchase.order.line")
        if pol_model is None:
            return None
        xped = (xped or "").strip()
        item = (item or "").strip()
        if not order or not xped or not item:
            return pol_model.browse()
        refs = {(order.name or "").strip(), (order.partner_ref or "").strip()}
        refs.discard("")
        digits = self._normalize_order_ref(xped)
        if xped not in refs and not (
            digits and any(reference_matches_digits(ref, digits) for ref in refs)
        ):
            return pol_model.browse()
        if not is_item_position(item):
            return pol_model.browse()
        lines = order.order_line.filtered(lambda line: not line.display_type)
        position = int(item)
        if not 1 <= position <= len(lines):
            return pol_model.browse()
        return lines[position - 1]

    @staticmethod
    def _match_line_by_supplier_code(lines, xml_product, issuer=None):
        """The line whose product the supplier's own code designates, if unique.

        The xml cProd is the supplier's catalogue code, and the supplierinfo
        that maps it to a product is not necessarily attached to the document
        issuer: a distributor issues the invoice while the codes in it belong to
        the manufacturer (measured: an NFe from NORGREN whose 5925-03 is only
        known on the AJC supplierinfo).

        With ``issuer`` given, only the issuer's own supplierinfo is
        considered: that is strong identity evidence. Without it, the lookup
        is the broader distributor/manufacturer fallback and is used only as
        a suggestion — it never preselects a persistent match source.
        """
        cprod = str(getattr(xml_product, "cProd", "") or "").strip()
        if not cprod:
            return lines.browse()
        domain = [("product_code", "=", cprod)]
        if issuer is not None:
            domain.append(("partner_id", "=", issuer.id))
        infos = lines.env["product.supplierinfo"].sudo().search(domain)
        if not infos:
            return lines.browse()
        products = infos.product_id | infos.product_tmpl_id.product_variant_id
        matching = lines.filtered(lambda line: line.product_id in products)
        return matching if len(matching) == 1 else lines.browse()

    @staticmethod
    def _match_line_by_quantity(lines, xml_product):
        """The line whose ordered quantity is the one the document prints.

        A suggestion only: a quantity does not prove the products are the
        same, so it is never preselected automatically and stays available in
        the operator's dropdown.
        """
        raw_quantity = getattr(xml_product, "qCom", None)
        try:
            quantity = float(raw_quantity)
        except (TypeError, ValueError):
            return lines.browse()
        matching = lines.filtered(lambda line: line.product_qty == quantity)
        return matching if len(matching) == 1 else lines.browse()

    @staticmethod
    def _match_line_by_product(lines, product):
        """The only line of the order carrying ``product``, when it is unique."""
        if not product:
            return lines.browse()
        matching = lines.filtered(lambda line: line.product_id == product)
        return matching if len(matching) == 1 else lines.browse()

    @staticmethod
    def _match_line_by_code(lines, xml_product):
        """The line whose product code the document prints, when it is unique.

        The internal reference and the barcode are compared first. Then comes
        containment, because suppliers often prefix their own code to ours:
        ``111.097 - F148.00001.02 - PINO DOBRADICA`` carries the
        ``F148.00001.02`` the buyer ordered, and an exact comparison misses it
        (which is how a document with three items ended up with no source).
        """
        cprod = str(getattr(xml_product, "cProd", "") or "").strip()
        ean = str(getattr(xml_product, "cEANTrib", "") or "").strip()
        if ean == "SEM GTIN":
            ean = ""
        exact = lines.browse()
        for line in lines:
            code = line.product_id.default_code or ""
            if cprod and code and code == cprod:
                exact |= line
            elif ean and line.product_id.barcode == ean:
                exact |= line
        if len(exact) == 1:
            return exact
        if exact or not cprod:
            # ambiguous exact match, or nothing to look for
            return lines.browse()
        contained = lines.filtered(
            lambda line: line.product_id.default_code
            and len(line.product_id.default_code) >= 4
            and line.product_id.default_code.lower() in cprod.lower()
        )
        return contained if len(contained) == 1 else lines.browse()

    @staticmethod
    def _match_line_single(lines, product):
        """The order has one line: it is the one, unless the products differ."""
        if len(lines) != 1:
            return lines.browse()
        if product and lines.product_id != product:
            return lines.browse()
        return lines

    @api.model
    def _order_has_xml_item(self, order, xml_product, product=None):
        """True when the order carries a line matching the XML item.

        Used to disambiguate a duplicated ``xPed`` (see ``match_po_line``):
        the product the operator resolved, the product code (``cProd``) or the
        barcode (``cEANTrib``) tells which order the XML line actually refers
        to. No blanket fallback here: when no competing order can be told
        apart, the caller leaves the match source empty for the operator
        instead of guessing.
        """
        lines = order.order_line.filtered(lambda line: not line.display_type)
        return bool(
            self._match_line_by_product(lines, product)
            or self._match_line_by_code(lines, xml_product)
        )

    @api.model
    def _collapse_candidates(self, candidates):
        """Collapse to one LOGICAL candidate and return it when unique.

        Without this, confirming a PO with purchase_stock installed always
        yields two rows (the PO line and its move) for what is commercially
        one line, defeating the unique-candidate auto-preselection:
        - a PO line and its own receipt move(s) count as one candidate, with
          the PO line kept as representative;
        - several moves of the SAME PO line (one PO received over several
          pickings) also collapse: their canonical bill-matching key
          (PO name + line position) is identical, so any of them will do;
        - unlinked moves (pickings with no PO, e.g. "simples remessa") stay
          distinct.
        """
        moves = candidates.filtered(lambda c: c.source_type == "stock_move")
        po_lines = candidates - moves
        # A PO line and the receipt move(s) it produced are one logical
        # candidate, and the PO line is the one to keep: it is the line the
        # operator ordered, the reference written on the bill derives from it,
        # and offering both only makes the dropdown longer. A move is offered
        # only when no PO line candidate stands for it — a pending receipt whose
        # order line is already fully invoiced, or a picking with no order
        # behind it at all (a "simples remessa").
        offered_po_line_ids = set(po_lines.mapped("po_line_id"))
        orphan_moves = moves.filtered(
            lambda c: not c.po_line_id or c.po_line_id not in offered_po_line_ids
        )
        move_representatives = {}
        for move in orphan_moves:
            # several moves of the same order line (one order received over
            # several pickings) share the same bill-matching key: any will do
            key = move.po_line_id or ("move", -move.id)
            move_representatives.setdefault(key, move)
        effective = po_lines | self.env[
            "l10n_br_fiscal.document.import.match.candidate"
        ].browse([m.id for m in move_representatives.values()])
        if len(effective) == 1:
            return effective
        return candidates.browse()
