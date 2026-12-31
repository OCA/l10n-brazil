# Copyright (C) 2026  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import logging
from collections import defaultdict, deque

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

# Width of the order reference the matching key is built on. The fiscal field
# was a Char(15) - the NF-e layout cap for xPed - but a buyer reference is not
# only the NF-e spelling: the purchase order of a customer may be named with a
# prefix of its own ("ACME/OC/26/40795", 16 characters), and truncating it makes
# every order of the same decade share the key ("ACME/OC/26/4079" for 40790 to
# 40799), i.e. two receipts become interchangeable. The bill matching only needs
# the two sides to agree, so the field is widened and the reference is kept
# whole; see the pre-migrate scripts of l10n_br_fiscal, l10n_br_account,
# l10n_br_stock_account and l10n_br_contract for the existing tables.
PARTNER_ORDER_SIZE = 32
PARTNER_ORDER_LINE_SIZE = 6


class DocumentImportWizard(models.TransientModel):
    """Generic match-source support for the fiscal document import wizard.

    Lives in l10n_br_fiscal_edi so every document importer (NFe, CTe, NFSe,
    future utility-bill importers...) inherits it through the generic
    wizard. The candidate view (l10n_br_fiscal.document.import.match.
    candidate) is document-agnostic: open purchase order lines and pending
    incoming picking moves of the issuer. Services documents (NFSe) simply
    see no picking candidates.

    Each specialized wizard surfaces the fields in its own tree view (Odoo
    tree views cannot be extended generically) and may override the
    ``_match_import_candidate`` hints extraction from its own binding.
    """

    _inherit = "l10n_br_fiscal.document.import.wizard"

    match_source_available = fields.Boolean(
        compute="_compute_match_source_available",
        help="True when the document issuer has open purchase order lines or "
        "pending incoming picking moves the imported lines can be matched "
        "against (requires the purchase and/or stock modules).",
    )

    @api.depends("issuer_partner_id", "company_id")
    def _compute_match_source_available(self):
        for wizard in self:
            if not wizard.issuer_partner_id:
                wizard.match_source_available = False
                continue
            company = wizard.company_id or wizard.env.company
            wizard.match_source_available = bool(
                wizard.env["l10n_br_fiscal.document.import.match.candidate"]
                .with_company(company)
                .search_count(
                    [
                        ("partner_id", "=", wizard.issuer_partner_id.id),
                        ("company_id", "=", company.id),
                    ],
                    limit=1,
                )
            )

    def _check_duplicate_match_sources(self):
        """Refuse two document lines claiming the same match source.

        The reference stamped on the imported document is (order, position):
        two lines sharing a source would write the same key on two bill lines,
        and the bill matching would consume the order line quantity twice. A
        supplier splitting one ordered line over two invoice lines is handled
        without the reference, or by splitting the quantity in the bill
        matching screen after the import.
        """
        seen = {}
        for line in self.imported_products_ids.filtered("match_source_id"):
            previous = seen.get(line.match_source_id.id)
            if previous is not None:
                raise UserError(
                    _(
                        "The match source %(match_source)s is selected twice: on the "
                        "document line %(first)s and on %(second)s. An order "
                        "line or a receipt move can be matched by one document "
                        "line only — clear one of them, or import the line "
                        "without a source and reconcile it in the bill "
                        "matching screen.",
                        match_source=line.match_source_id.display_name,
                        first=previous.product_code or previous.product_name,
                        second=line.product_code or line.product_name,
                    )
                )
            seen[line.match_source_id.id] = line

    def _find_existing_document_for_import(self):
        """The imported document already known by its access key, if any.

        Scoped on the wizard company: a document of another company with the
        same key must not absorb the import.
        """
        key = (self.document_key or "").replace(" ", "")
        if not key:
            return self.env["l10n_br_fiscal.document"]
        return self.env["l10n_br_fiscal.document"].search(
            [
                ("document_key", "=", key),
                ("company_id", "=", (self.company_id or self.env.company).id),
                ("imported_document", "=", True),
            ],
            limit=1,
        )

    def _import_edoc(self):
        self._check_duplicate_match_sources()
        existing_document = self._find_existing_document_for_import()
        res = super()._import_edoc()
        if existing_document:
            # Re-importing a document already known by its key must not
            # rewrite the origin references it already carries: they may
            # already have fed a bill or a receipt matching.
            self._check_existing_document_origin(existing_document)
        else:
            # carried into the generic flow so every document importer gets the
            # match-source reference write-back for free
            self._propagate_match_source_to_document(self.document_id)
        return res

    def _get_match_service(self):
        """The origin engine, shared with every other import entry point."""
        return self.env["l10n_br_fiscal.document.import.match"]

    def _match_import_candidate(self, xml_product, product_id):
        """Preselect the match source of the line (see the origin engine)."""
        return self._get_match_service().match_candidate(
            self.company_id or self.env.company,
            self.issuer_partner_id,
            xml_product,
            product_id,
        )

    def _import_match_line(self, xml_product, product_id):
        """Hook of the base wizard: the line the document refers to, if any."""
        return self._match_import_candidate(xml_product, product_id)

    def _import_match_line_values(self, match_line, xml_product):
        """Hook of the base wizard: the values coming from the match source.

        The reference the document itself prints on the item is kept on the
        line even when no source matches, so the operator (and the import)
        can compare it with the source that is proposed.
        """
        return {
            "document_partner_order": (getattr(xml_product, "xPed", "") or "").strip(),
            "document_partner_order_line": (
                getattr(xml_product, "nItemPed", "") or ""
            ).strip(),
            "match_source_id": match_line.id or False,
        }

    def _normalize_order_ref(self, reference):
        """Digits of a buyer order reference (see the origin engine)."""
        return self._get_match_service()._normalize_order_ref(reference)

    def _search_orders_by_reference(self, xped):
        """Orders the xPed designates (see the origin engine)."""
        return self._get_match_service().search_orders_by_reference(
            self.company_id or self.env.company,
            self.issuer_partner_id,
            xped,
        )

    def _match_po_line(self, xml_product, product=None):
        """The order line the XML hints designate (see the origin engine)."""
        return self._get_match_service().match_po_line(
            self.company_id or self.env.company,
            self.issuer_partner_id,
            xml_product,
            product,
        )

    def _order_has_xml_item(self, order, xml_product, product=None):
        """True when the order carries a line matching the XML item."""
        return self._get_match_service()._order_has_xml_item(
            order, xml_product, product
        )

    def _collapse_candidates(self, candidates):
        """One logical candidate, when unique (see the origin engine)."""
        return self._get_match_service()._collapse_candidates(candidates)

    def _matched_origin_references(self, edoc):
        """Yield the (fiscal line, canonical reference) pairs to stamp.

        The reference is the (order name, 1-based position) of the selected
        match source, truncated to the layout sizes. Both the new-document
        write-back and the existing-document check go through here so they
        pair wizard lines and fiscal lines the same way.
        """
        # NB: a product may legitimately appear on several XML lines (the
        # supplier splitting his own invoice, or shipping the same product
        # twice). A product-keyed dict would keep only the LAST wizard line
        # and stamp the same source on every fiscal line of that product, so
        # the wizard lines are consumed in ORDER instead: the XML lines and
        # the fiscal lines are built in the same order, hence the n-th fiscal
        # line of a product pairs with the n-th wizard line of that product.
        wizard_lines = self.imported_products_ids
        if not wizard_lines.filtered("match_source_id"):
            return
        by_product = defaultdict(deque)
        by_code = defaultdict(deque)
        for wizard_line in wizard_lines:
            if wizard_line.product_id:
                by_product[wizard_line.product_id.id].append(wizard_line)
            if wizard_line.product_code:
                by_code[wizard_line.product_code].append(wizard_line)
        consumed = set()

        def _pop(queue):
            """Next not-yet-consumed wizard line of a product queue."""
            while queue:
                candidate = queue.popleft()
                if candidate.id not in consumed:
                    consumed.add(candidate.id)
                    return candidate
            return None

        for line in edoc.fiscal_line_ids:
            wizard_line = None
            if line.product_id:
                wizard_line = _pop(by_product[line.product_id.id])
                if not wizard_line:
                    wizard_line = _pop(by_code[line.product_id.default_code])
            if not wizard_line or not wizard_line.match_source_id:
                continue
            source = wizard_line.match_source_id
            if source.source_type == "po_line":
                reference = (source.ref_name, str(source.line_no))
            elif source.po_ref:
                # move linked to a PO line: use the canonical PO key
                reference = (source.po_ref, str(source.po_line_no))
            else:
                continue
            yield (
                line,
                (
                    (reference[0] or "")[:PARTNER_ORDER_SIZE],
                    (reference[1] or "")[:PARTNER_ORDER_LINE_SIZE],
                ),
            )

    def _check_existing_document_origin(self, edoc):
        """Refuse a re-import that would rewrite the origin of a known document.

        Only a document created by this import gets its references stamped:
        on an existing one they may already have fed a bill or a receipt
        matching. A reference already stored that disagrees with the wizard
        pick stops the import explicitly instead of being overwritten in
        silence.
        """
        for line, reference in self._matched_origin_references(edoc):
            current = (
                (line.partner_order or "").strip(),
                (line.partner_order_line or "").strip(),
            )
            wanted = (reference[0].strip(), reference[1].strip())
            if current[0] and current != wanted:
                raise UserError(
                    _(
                        "The fiscal document %(document)s already exists and "
                        "its line for %(product)s is linked to order %(order)s "
                        "item %(current_item)s; the selected match source "
                        "points to order %(new_order)s item %(new_item)s. "
                        "Re-importing does not rewrite the origin of an "
                        "existing document: clear the match source or correct "
                        "the reference on the document.",
                        document=edoc.display_name,
                        product=(line.product_id.display_name or line.name or ""),
                        order=current[0],
                        current_item=current[1] or "?",
                        new_order=wanted[0],
                        new_item=wanted[1] or "?",
                    )
                )

    def _propagate_match_source_to_document(self, edoc):
        """Carry the wizard's match sources onto the fiscal document lines as
        the canonical (partner_order, partner_order_line) = (PO name, 1-based
        line position) key.

        Those keys are optional in most document layouts, so most supplier
        XMLs carry nothing. When the operator (or the auto-preselection)
        picked a match source, the import synthesizes the key the supplier
        didn't send: it lands on the fiscal line (l10n_br_fiscal.document.
        line.mixin fields, available on every document type), flows to the
        stored related fields on account.move.line (l10n_br_account) and
        lets stock_picking_bill_matching reconcile the bill against the
        receipt with no hard dependency between the modules. Service
        documents (NFSe) and others without stock matching keep the
        reference as navigation/tracing metadata.

        Runs on a document created by this import only (see
        ``_check_existing_document_origin``). Document lines without a
        selected match source are left untouched; a line whose document
        carried its own xPed / nItemPed but which the operator pointed at
        another order line gets the operator's reference and a warning in the
        log — the wizard already shows the contradiction on the line (see
        ``match_source_conflict``), so it never happens in silence.
        """
        for line, reference in self._matched_origin_references(edoc):
            if (line.partner_order, line.partner_order_line) not in (
                (False, False),
                ("", ""),
                reference,
            ):
                # The document carried its own xPed/nItemPed and the operator
                # picked another order line: the pick wins (it is the explicit
                # decision, and the wizard flags the contradiction on the line
                # as match_source_conflict), but it must not happen in silence.
                _logger.warning(
                    "bill matching reference of %s overwritten by the operator: "
                    "the document says %s item %s, the match source says %s item %s",
                    edoc.document_key or edoc.document_number,
                    line.partner_order,
                    line.partner_order_line,
                    *reference,
                )
            line.partner_order = reference[0]
            line.partner_order_line = reference[1]
