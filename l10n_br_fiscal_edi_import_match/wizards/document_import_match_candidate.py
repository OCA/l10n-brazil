# Copyright (C) 2026  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import hashlib
import logging

from odoo import _, api, fields, models, tools
from odoo.osv import expression
from odoo.tools.float_utils import float_compare

_logger = logging.getLogger(__name__)

# Position of a purchase.order.line inside its order (the nItemPed semantic:
# 1-based position, NOT the sequence field which defaults to 10 for every
# interface-created line). Only the accountable lines are counted: a section
# or a note the buyer dropped in the order is not an item of the document, so
# counting it would shift every position after it (nItemPed 2 would designate
# the first product of a "section + 2 products" order). Kept as a SQL
# fragment so the candidate view and the bill-matching reference derivation
# stay perfectly aligned.
PO_LINE_POSITION_SQL = """(
    SELECT COUNT(*) FROM purchase_order_line pol_pos
    WHERE pol_pos.order_id = {pol_alias}.order_id
      AND pol_pos.display_type IS NULL
      AND (pol_pos.sequence, pol_pos.id) <= ({pol_alias}.sequence, {pol_alias}.id)
)::int"""

# Where the fingerprint of the query the SQL view was last built with is kept:
# the view depends on which models are installed, see _register_hook().
CANDIDATE_VIEW_PARAM = "l10n_br_fiscal_edi_import_match.candidate_view"


class ImportMatchCandidate(models.Model):
    """Union view of the pre-existing documents an imported fiscal document
    line can be matched against: open purchase order lines and pending
    incoming picking moves of the document issuer.

    Document-type agnostic: shared by the NFe import wizard today and
    available to any other fiscal document importer (NFSe, CTe, utility
    bills...) inheriting the generic import wizard. For services (NFSe) the
    stock branch simply yields nothing while the purchase branch works for
    service lines as well.

    Ids encode the source: positive ids are ``purchase.order.line`` ids,
    negative ids are ``-stock.move`` ids (same trick as
    ``picking.bill.line.match``).

    Soft dependency: the SQL view is built only from the models actually
    installed (``purchase`` and/or ``stock``), so this module keeps no hard
    dependency on either. With neither installed the view is empty and the
    import wizards fall back to the plain product picker. The view is
    rebuilt in post_init_hook with the full registry (at module-graph time
    the optional models are not loaded yet).
    """

    _name = "l10n_br_fiscal.document.import.match.candidate"
    _description = "Fiscal Document Import Match Source Candidate"
    _auto = False
    # the reference of the source is what the operator reads in the picker;
    # without it the dropdown labelled every candidate "model,<id>"
    _rec_name = "ref_name"
    # Newest document first: an imported bill is nearly always for a recent
    # order, and the previous alphabetical order put the OLDEST open order of
    # the supplier at the top of the dropdown - the exact opposite of the
    # likely one, for a customer whose order names are numbered sequentially.
    # The picking candidates come before the bare PO lines (a receipt is more
    # precise than an order), then the date decides, then the reference.
    _order = "source_type desc, date_ref desc, ref_name, line_no"

    source_type = fields.Selection(
        selection=[
            ("stock_move", "Incoming Picking Line"),
            ("po_line", "Purchase Order Line"),
        ],
        readonly=True,
    )
    product_id = fields.Many2one(comodel_name="product.product", readonly=True)
    uom_id = fields.Many2one(comodel_name="uom.uom", readonly=True)
    qty = fields.Float(string="Open Quantity", readonly=True)
    price_unit = fields.Float(readonly=True)
    date_ref = fields.Date(
        string="Document Date",
        readonly=True,
        help="Order date for a purchase order line, scheduled date for a "
        "pending receipt. Drives the proposal order of the candidates.",
    )
    partner_id = fields.Many2one(comodel_name="res.partner", readonly=True)
    company_id = fields.Many2one(comodel_name="res.company", readonly=True)
    ref_name = fields.Char(string="Source Reference", readonly=True)
    line_no = fields.Integer(string="Line Position", readonly=True)
    # for moves linked to a PO: the PO name and the PO line position, i.e.
    # the canonical bill-matching key (xPed/nItemPed semantics):
    po_ref = fields.Char(string="Purchase Order", readonly=True)
    po_line_no = fields.Integer(string="PO Line Position", readonly=True)
    po_line_id = fields.Integer(
        readonly=True,
        help="purchase.order.line id: the line itself for po_line candidates, "
        "the linked PO line (purchase_line_id) for stock_move candidates. "
        "Used to collapse a PO line and its own receipt move into a single "
        "logical candidate.",
    )
    order_id = fields.Integer(readonly=True)
    picking_id = fields.Integer(readonly=True)
    analytic_distribution = fields.Json(
        readonly=True,
        help="Analytic distribution carried by the source line, copied onto "
        "the bill lines the import creates so the analytic plan of the order "
        "is not lost when the supplier bill replaces it.",
    )

    @api.model
    def _register_hook(self):
        """Rebuild the SQL view once the FULL registry is loaded.

        init() runs with the module's own registry slice only, so the view
        may be built without the optional purchase/stock branches (their
        models load after l10n_br_fiscal_edi in the graph).
        _register_hook runs after the whole registry is ready — the Odoo 16
        equivalent of a post_init_hook that also fires on module updates
        (post_init_hook only runs on new installs there).
        """
        res = super()._register_hook()
        try:
            self.refresh_view()
        except Exception:
            _logger.exception("could not refresh the match candidate view")
        return res

    def _register_hook(self):
        """Keep the view in step with the models that are actually installed.

        ``init()`` builds it once, when THIS module is installed or updated.
        A module arriving later never rebuilds it: with ``purchase`` installed
        after this one - the usual order, since nothing here depends on it -
        the view keeps the branches of the models that existed at install time
        and silently returns no candidate for the ones that came after, with no
        error anywhere. Rebuilding only when the query changed keeps this to
        one DDL per change, and makes the install order irrelevant.
        """
        signature = self._candidate_view_signature()
        params = self.env["ir.config_parameter"].sudo()
        if params.get_param(CANDIDATE_VIEW_PARAM) == signature:
            return
        self.refresh_view()
        params.set_param(CANDIDATE_VIEW_PARAM, signature)

    @property
    def _table_query(self):
        """Fallback definition used at install time (see post_init_hook).

        The view is built only from the models actually installed
        (``purchase`` and/or ``stock``). At module-graph time those models
        may not be in the registry yet, so this can degrade to the empty
        view; post_init_hook then rebuilds it with the full registry.
        """
        return " UNION ALL ".join(self._view_queries())

    def init(self):
        # Rebuild on every module install/update: the ORM runs init() for
        # _auto=False models with the module's own registry slice only, so
        # the view may still be built without the optional purchase/stock
        # branches here — post_init_hook (full registry) always fixes it
        # right after. The reverse order is what matters: init() guarantees
        # the view exists when l10n_br_fiscal_edi is merely updated, since
        # Odoo 16 only runs post_init_hook on new installs.
        self.refresh_view()

    @api.model
    def _view_queries(self):
        queries = []
        if self.env.get("stock.move") is not None:
            queries.append(self._select_stock_move())
        if self.env.get("purchase.order.line") is not None:
            queries.append(self._select_po_line())
        if not queries:
            queries.append(self._select_empty())
        return queries

    @api.model
    def refresh_view(self):
        tools.drop_view_if_exists(self.env.cr, self._table)
        self.env.cr.execute(
            # pylint: disable=sql-injection
            f"CREATE OR REPLACE VIEW {self._table} AS ({self._table_query})"
        )
        _logger.info("rebuilt SQL view %s", self._table)

    def _candidate_view_signature(self):
        """Fingerprint of the query the view is supposed to hold."""
        return hashlib.sha1(self._table_query.encode()).hexdigest()

    def _select_po_line(self):
        return f"""
            SELECT
                pol.id AS id,
                'po_line' AS source_type,
                pol.product_id AS product_id,
                pol.product_uom AS uom_id,
                pol.product_qty - pol.qty_invoiced AS qty,
                pol.price_unit AS price_unit,
                po.date_order::date AS date_ref,
                po.partner_id AS partner_id,
                po.company_id AS company_id,
                po.name AS ref_name,
                {PO_LINE_POSITION_SQL.format(pol_alias="pol")} AS line_no,
                po.name AS po_ref,
                {PO_LINE_POSITION_SQL.format(pol_alias="pol")} AS po_line_no,
                pol.id AS po_line_id,
                pol.order_id AS order_id,
                NULL::int AS picking_id,
                pol.analytic_distribution AS analytic_distribution
            FROM purchase_order_line pol
            JOIN purchase_order po ON po.id = pol.order_id
            WHERE po.state IN ('purchase', 'done')
              AND pol.product_id IS NOT NULL
              AND pol.product_qty > pol.qty_invoiced
        """

    def _select_stock_move(self):
        has_pol_link = self._stock_move_has_purchase_line()
        if has_pol_link:
            po_ref_sql = """(
                SELECT po2.name FROM purchase_order_line pol2
                JOIN purchase_order po2 ON po2.id = pol2.order_id
                WHERE pol2.id = sm.purchase_line_id
            )"""
            po_line_no_sql = f"""(
                SELECT {PO_LINE_POSITION_SQL.format(pol_alias="pol3")}
                FROM purchase_order_line pol3
                WHERE pol3.id = sm.purchase_line_id
            )"""
            po_line_id_sql = "sm.purchase_line_id"
            price_sql = """(
                SELECT pol4.price_unit FROM purchase_order_line pol4
                WHERE pol4.id = sm.purchase_line_id
            )"""
            analytic_sql = """(
                SELECT pol5.analytic_distribution FROM purchase_order_line pol5
                WHERE pol5.id = sm.purchase_line_id
            )"""
        else:
            po_ref_sql = "NULL::varchar"
            po_line_no_sql = "NULL::int"
            po_line_id_sql = "NULL::int"
            price_sql = "0.0"
            analytic_sql = "NULL::jsonb"
        return f"""
            SELECT
                -sm.id AS id,
                'stock_move' AS source_type,
                sm.product_id AS product_id,
                sm.product_uom AS uom_id,
                -- Odoo 18 keeps the reserved quantity in `quantity` (the sum of the
                -- move lines): subtracting it would drop every reserved receipt.
                -- The moves already over are filtered out by the state below.
                sm.product_uom_qty AS qty,
                {price_sql} AS price_unit,
                sp.scheduled_date::date AS date_ref,
                sp.partner_id AS partner_id,
                sm.company_id AS company_id,
                sp.name AS ref_name,
                (
                    SELECT COUNT(*) FROM stock_move sm_pos
                    WHERE sm_pos.picking_id = sm.picking_id
                      AND sm_pos.id <= sm.id
                )::int AS line_no,
                {po_ref_sql} AS po_ref,
                {po_line_no_sql} AS po_line_no,
                {po_line_id_sql} AS po_line_id,
                NULL::int AS order_id,
                sm.picking_id AS picking_id,
                {analytic_sql} AS analytic_distribution
            FROM stock_move sm
            JOIN stock_picking sp ON sp.id = sm.picking_id
            JOIN stock_picking_type spt ON spt.id = sp.picking_type_id
            JOIN product_product pp ON pp.id = sm.product_id
            JOIN product_template ptmpl ON ptmpl.id = pp.product_tmpl_id
            WHERE spt.code = 'incoming'
              AND sm.state NOT IN ('done', 'cancel')
              AND sm.product_id IS NOT NULL
              AND sm.product_uom_qty > 0
              AND ptmpl.type IN ('product', 'consu')
        """

    def _stock_move_has_purchase_line(self):
        """purchase_line_id is added to stock.move by purchase_stock only."""
        self.env.cr.execute(
            """
            SELECT 1 FROM information_schema.columns
            WHERE table_name = 'stock_move' AND column_name = 'purchase_line_id'
            """
        )
        return bool(self.env.cr.fetchone())

    def _select_empty(self):
        return """
            SELECT
                0 AS id,
                NULL::varchar AS source_type,
                NULL::int AS product_id,
                NULL::int AS uom_id,
                0.0 AS qty,
                0.0 AS price_unit,
                NULL::date AS date_ref,
                NULL::int AS partner_id,
                NULL::int AS company_id,
                NULL::varchar AS ref_name,
                NULL::int AS line_no,
                NULL::varchar AS po_ref,
                NULL::int AS po_line_no,
                NULL::int AS po_line_id,
                NULL::int AS order_id,
                NULL::int AS picking_id,
                NULL::jsonb AS analytic_distribution
            WHERE false
        """

    def name_get(self):
        """Label carrying everything the choice is made on.

        The operator picks a source in a dropdown, so the row itself has to say
        what distinguishes two candidates for the same product: the open
        quantity, the price and the date of the source line, next to its
        reference. A label reduced to "PO #line - product" leaves the choice to
        the order of the list, which is how a bill ends up reconciled against
        the wrong receipt.
        """
        result = []
        for rec in self:
            product = rec.product_id
            code = f"[{product.default_code}] " if product.default_code else ""
            kind = _("Picking") if rec.source_type == "stock_move" else _("PO")
            parts = [
                f"{kind} {rec.ref_name} #{rec.line_no}",
                f"{code}{product.name}",
                f"{rec.qty:g} {rec.uom_id.name}",
            ]
            if rec.price_unit:
                parts.append(f"@ {rec.price_unit:.2f}")
            if rec.date_ref:
                parts.append(rec.date_ref.strftime("%Y-%m-%d"))
            if rec.source_type == "stock_move" and rec.po_ref:
                parts.append(f"({_('PO')} {rec.po_ref} #{rec.po_line_no})")
            result.append((rec.id, " - ".join(parts)))
        return result

    @api.model
    def _candidate_strength(self, product_id, quantity=None):
        """How strongly the candidate answers the wizard line, 2 / 1 / 0.

        2 - same product AND the same open quantity as the document line. The
            two independent facts that make it the likely source; a partially
            received order carries a smaller open quantity, so this really does
            discriminate and is not a tautology;
        1 - same product only;
        0 - another product.

        The price is deliberately not part of the grade: it is renegotiated
        between the order and the bill often enough to be misleading, and the
        candidate label prints it for the operator to see.
        """
        self.ensure_one()
        if not product_id or self.product_id.id != product_id:
            return 0
        if quantity is not None and not float_compare(
            self.qty, quantity, precision_digits=2
        ):
            return 2
        return 1

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        """Search by PO name, picking name, PO line reference or product.

        When the wizard passes the edited line's product in the context
        (``line_product_id``, and its quantity in ``line_quantity``), the
        candidates are graded: ``**`` when the product AND the open quantity
        match the document line, ``*`` when only the product does, no prefix
        otherwise. The graded ones come first, strongest first, and the rest
        keep the view order. The search is not restricted: any other candidate
        stays selectable, so an operator can always fix a wrong product
        mapping. The marks live only in the suggestion list —
        ``name_get``/``display_name`` are untouched.
        """
        args = list(args or [])
        if name:
            domain = expression.OR(
                [
                    [("ref_name", operator, name)],
                    [("po_ref", operator, name)],
                    [("product_id", operator, name)],
                ]
            )
            args = expression.AND([args, domain])
        records = self.search(args, limit=limit)
        line_product_id = self.env.context.get("line_product_id")
        if not line_product_id:
            return records.name_get()
        line_quantity = self.env.context.get("line_quantity")
        labels = dict(records.name_get())
        position = {rec_id: index for index, rec_id in enumerate(records.ids)}
        graded = [
            (rec._candidate_strength(line_product_id, line_quantity), rec.id)
            for rec in records
        ]
        graded.sort(key=lambda pair: (-pair[0], position[pair[1]]))
        prefix = {2: "** ", 1: "* "}
        return [
            (rec_id, prefix.get(strength, "") + labels[rec_id])
            for strength, rec_id in graded
        ]

    def action_open_source(self):
        self.ensure_one()
        if self.source_type == "po_line" and self.env.get("purchase.order"):
            model, res_id = "purchase.order", self.order_id
        elif self.source_type == "stock_move" and self.env.get("stock.picking"):
            model, res_id = "stock.picking", self.picking_id
        else:
            return
        return {
            "name": _("Match Source"),
            "type": "ir.actions.act_window",
            "target": "new",
            "views": [[False, "form"]],
            "res_model": model,
            "res_id": res_id,
        }
