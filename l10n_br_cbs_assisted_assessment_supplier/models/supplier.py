# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_br_assisted_assessment.constants import (
    DIVERGENCE_CREDIT_DENIED,
    LINE_CREDIT,
    TRIBUTE_CBS,
)
from odoo.addons.l10n_br_cbs_assisted_assessment.constants import (
    PAYMENT_TYPE_RAD,
    SERVICE_WITHHOLDINGS,
)

CREDIT_TAKES = "credits"
CREDIT_NONE = "no_credit"
CREDIT_PARTIAL = "partial"
CREDIT_UNKNOWN = "unknown"
CREDIT_STATUSES = [
    (CREDIT_TAKES, "Takes Credit"),
    (CREDIT_NONE, "Does Not Take Credit"),
    (CREDIT_PARTIAL, "Partial Credit"),
    (CREDIT_UNKNOWN, "No Credit Position"),
]

COLLECTION_WE_PAY = "we_pay"
COLLECTION_SUPPLIER = "collects"
COLLECTION_UNKNOWN = "unknown"
COLLECTION_STATUSES = [
    (COLLECTION_WE_PAY, "We Pay as Acquirer"),
    (COLLECTION_SUPPLIER, "Supplier Collects"),
    (COLLECTION_UNKNOWN, "No Collection Position"),
]
# One earlier file is not a habit. Two months in which the supplier collected,
# and more of those than months in which we paid the RAD, are the history.
USUAL_COLLECTION_PERIODS = 2

AMOUNT_FIELDS = (
    "inbound_cbs",
    "credit_appropriated",
    "credit_not_appropriable",
    "credit_suspended",
    "credit_denied",
    "rad_paid",
)


class CbsAssessmentSupplier(models.Model):
    _name = "l10n_br_cbs_assisted_assessment.supplier"
    _description = "CBS supplier in an assisted assessment period"
    _order = "period_id, tax_id, supplier_key, id"

    period_id = fields.Many2one(
        comodel_name="l10n_br_assisted_assessment.period",
        string="Period",
        required=True,
        ondelete="cascade",
        index=True,
    )
    period_name = fields.Char(
        related="period_id.name",
        string="Assessment Period",
        help="Period label used by the graph, so the months run from the "
        "earliest to the latest.",
    )
    company_id = fields.Many2one(
        related="period_id.company_id",
        store=True,
        index=True,
    )
    currency_id = fields.Many2one(related="company_id.currency_id")
    partner_id = fields.Many2one(
        comodel_name="res.partner",
        string="Supplier",
        ondelete="set null",
        index=True,
    )
    supplier_key = fields.Char(
        required=True,
        index=True,
        help="Normalized tax id of the supplier, or the partner or document "
        "key when the files did not bring a tax id.",
    )
    tax_id = fields.Char(
        string="Tax ID",
        help="Supplier tax id, digits only. A withholding without a fiscal "
        "document keeps the supplier tax id from the file.",
    )
    tax_framework = fields.Selection(
        related="partner_id.tax_framework",
        string="Tax Framework",
        help="Fiscal regime of the partner. It explains the row and does not "
        "decide the credit or the collection.",
    )
    inbound_cbs = fields.Monetary(
        string="Inbound CBS",
        help="CBS booked on authorized inbound documents of this supplier in "
        "the period.",
    )
    credit_appropriated = fields.Monetary(
        string="Appropriated Credit",
        help="Credit the tax administration marked as appropriated.",
    )
    credit_not_appropriable = fields.Monetary(
        string="Non-appropriable Credit",
        help="Credit marked as non-appropriable or expired.",
    )
    credit_suspended = fields.Monetary(string="Suspended Credit")
    credit_denied = fields.Monetary(
        string="Credit Not Granted",
        help="Booked credit the reconciliation reported as not granted.",
    )
    rad_paid = fields.Monetary(
        string="RAD Paid by Us",
        help="Principal of acquirer RAD withholdings for this supplier. A RAD "
        "that extinguished our own debit is not included.",
    )
    credit_status = fields.Selection(
        selection=CREDIT_STATUSES,
        string="Credit",
        required=True,
    )
    collection_status = fields.Selection(
        selection=COLLECTION_STATUSES,
        string="Collection",
        required=True,
    )
    rad_after_collecting = fields.Boolean(
        string="RAD After Usual Collection",
        help="Earlier CBS files for this supplier show the supplier collecting "
        "in at least two periods, and more often than an acquirer RAD, while "
        "this period has an acquirer RAD. It only reads those files. It does "
        "not forecast the partner's tax regime.",
    )
    history_ids = fields.Many2many(
        comodel_name="l10n_br_cbs_assisted_assessment.supplier",
        compute="_compute_history_ids",
        string="Other Periods",
    )

    _sql_constraints = [
        (
            "period_supplier_uniq",
            "unique(period_id, supplier_key)",
            "This supplier was already computed for the assessment period.",
        ),
    ]

    @api.depends("company_id", "supplier_key")
    def _compute_history_ids(self):
        """Other months of this supplier, from the files already stored."""
        for supplier in self:
            if not supplier.supplier_key or not supplier.company_id:
                supplier.history_ids = self.browse()
                continue
            supplier.history_ids = self.search(
                [
                    ("id", "!=", supplier.id),
                    ("company_id", "=", supplier.company_id.id),
                    ("supplier_key", "=", supplier.supplier_key),
                ]
            )

    @api.depends("partner_id.display_name", "tax_id", "supplier_key")
    def _compute_display_name(self):
        for supplier in self:
            supplier.display_name = (
                supplier.partner_id.display_name
                or supplier.tax_id
                or supplier.supplier_key
                or _("Supplier")
            )

    @api.model_create_multi
    def create(self, vals_list):
        self._check_computed()
        return super().create(vals_list)

    def write(self, vals):
        self._check_computed()
        return super().write(vals)

    def unlink(self):
        self._check_computed()
        return super().unlink()

    def _check_computed(self):
        """Rows are rebuilt from the files and are not edited by hand."""
        if not self.env.su:
            raise UserError(
                _("Supplier rows are computed from the CBS assessment files.")
            )

    def action_open(self):
        """Rebuild every visible CBS period and open the supplier board."""
        periods = self.env["l10n_br_assisted_assessment.period"].search(
            [("tribute", "=", TRIBUTE_CBS)]
        )
        self._refresh(periods)
        return self._window_action(
            [("period_id", "in", periods.ids)],
            _("CBS Suppliers"),
            view_mode="pivot,graph,list,form",
        )

    def _window_action(self, domain, name, view_mode="list,form"):
        return {
            "type": "ir.actions.act_window",
            "name": name,
            "res_model": self._name,
            "view_mode": view_mode,
            "domain": domain,
            "context": {"create": False, "edit": False, "delete": False},
        }

    def _read_group_orderby(self, order, groupby_terms, query):
        """Group periods from the earliest month to the latest.

        The period model is ordered newest first, and grouping by that
        many2one follows it. The reverse direction restores the calendar,
        so September comes before November in the pivot.
        """
        if order:
            terms = []
            for term in order.split(","):
                stripped = term.strip()
                head, _, tail = stripped.partition(" ")
                direction = tail.split()[0].upper() if tail else "ASC"
                if head == "period_id" and direction != "DESC":
                    terms.append("period_id DESC")
                else:
                    terms.append(stripped)
            order = ", ".join(terms)
        return super()._read_group_orderby(order, groupby_terms, query)

    def _refresh(self, periods):
        """Replace the stored rows of ``periods`` with a fresh reading."""
        periods = periods.filtered(lambda period: period.tribute == TRIBUTE_CBS)
        if not periods:
            return self.browse()
        rows = []
        for period in periods:
            rows.extend(self._rows_for_period(period))
        previous = self.sudo().search([("period_id", "in", periods.ids)])
        self._mark_rad_after_collecting(rows, periods, previous)
        previous.unlink()
        if not rows:
            return self.browse()
        return self.sudo().create(rows)

    def _mark_rad_after_collecting(self, rows, periods, previous):
        """Flag a RAD that follows a supplier who usually collected.

        The months being rebuilt and the rows already stored for the other
        months of the same supplier are read together. A later month keeps
        its flag when an earlier month is rebuilt on its own.
        """
        period_by_id = {period.id: period for period in periods}
        keys = set()
        for row in rows:
            period = period_by_id[row["period_id"]]
            keys.add((period.company_id.id, row["supplier_key"]))
        for supplier in previous:
            keys.add((supplier.company_id.id, supplier.supplier_key))
        if not keys:
            return
        stored = (
            self.sudo()
            .search(
                [
                    ("period_id", "not in", periods.ids),
                    ("company_id", "in", periods.company_id.ids),
                    ("supplier_key", "in", [key for _company, key in keys]),
                ]
            )
            .filtered(
                lambda supplier: (supplier.company_id.id, supplier.supplier_key) in keys
            )
        )
        grouped = {}
        for row in rows:
            period = period_by_id[row["period_id"]]
            identity = (period.company_id.id, row["supplier_key"])
            grouped.setdefault(identity, []).append(
                (period.per_apur, row["collection_status"], row, self.browse())
            )
        for supplier in stored:
            identity = (supplier.company_id.id, supplier.supplier_key)
            grouped.setdefault(identity, []).append(
                (
                    supplier.period_id.per_apur,
                    supplier.collection_status,
                    None,
                    supplier,
                )
            )
        enable = self.browse()
        disable = self.browse()
        for items in grouped.values():
            for per_apur, status, row, supplier in items:
                earlier = [
                    earlier_status
                    for earlier_apur, earlier_status, _row, _supplier in items
                    if earlier_apur < per_apur
                    and earlier_status in (COLLECTION_SUPPLIER, COLLECTION_WE_PAY)
                ]
                flag = self._rad_after_collecting(status, earlier)
                if row is not None:
                    row["rad_after_collecting"] = flag
                elif supplier.rad_after_collecting != flag:
                    if flag:
                        enable |= supplier
                    else:
                        disable |= supplier
        if enable:
            enable.sudo().write({"rad_after_collecting": True})
        if disable:
            disable.sudo().write({"rad_after_collecting": False})

    @staticmethod
    def _rad_after_collecting(status, earlier_statuses):
        """Return whether this period's RAD breaks a collecting habit.

        ``earlier_statuses`` holds only months that already answered the
        collection question. The partner's tax regime is not an answer.
        """
        if status != COLLECTION_WE_PAY:
            return False
        collects = earlier_statuses.count(COLLECTION_SUPPLIER)
        we_pay = earlier_statuses.count(COLLECTION_WE_PAY)
        return collects >= USUAL_COLLECTION_PERIODS and collects > we_pay

    def _rows_for_period(self, period):
        buckets = {}
        vat_by_key = self._absorb_withholdings(period, buckets)
        self._absorb_credits(period, buckets, vat_by_key)
        self._absorb_denied(period, buckets, vat_by_key)
        self._absorb_inbound(period, buckets)
        tolerance = period.company_id.assessment_tolerance or 0.01
        rows = []
        for key, bucket in buckets.items():
            amounts = self._rounded_amounts(period, bucket)
            if not self._has_signal(amounts, tolerance):
                continue
            partner = bucket["partner"] or self._partner_by_tax_id(
                period.company_id, bucket["tax_id"]
            )
            rows.append(
                {
                    "period_id": period.id,
                    "partner_id": partner.id,
                    "supplier_key": key,
                    "tax_id": bucket["tax_id"],
                    "credit_status": self._credit_status(amounts, tolerance),
                    "collection_status": self._collection_status(amounts, tolerance),
                    **amounts,
                }
            )
        return rows

    def _absorb_withholdings(self, period, buckets):
        """Acquirer RAD only. A RAD that paid our own debit stays out.

        The supplier is the partner of the matched inbound document. The tax
        id from the file is the fallback when that document is missing.
        """
        lines = self.env["l10n_br_cbs_assisted_assessment.payment.line"].search(
            [
                ("period_id", "=", period.id),
                ("payment_id.service", "=", SERVICE_WITHHOLDINGS),
                ("payment_id.payment_type", "=", PAYMENT_TYPE_RAD),
            ]
        )
        vat_by_key = {}
        for line in lines:
            partner = line.document_id.partner_id
            tax_id = self._tax_id(partner.vat) or self._tax_id(line.counterparty_vat)
            key = self._supplier_key(partner, tax_id, line.document_key)
            if line.document_key and tax_id:
                vat_by_key.setdefault(line.document_key, tax_id)
            self._add(buckets, key, partner, rad_paid=line.amount_principal)
        return vat_by_key

    def _absorb_credits(self, period, buckets, vat_by_key):
        credit_lines = period.line_ids.filtered(
            lambda line: line.line_type == LINE_CREDIT
        )
        for line in credit_lines:
            partner = line.document_id.partner_id
            tax_id = self._tax_id(partner.vat) or vat_by_key.get(line.document_key)
            key = self._supplier_key(partner, tax_id or "", line.document_key)
            appropriation = self._appropriation(line)
            self._add(
                buckets,
                key,
                partner,
                credit_appropriated=appropriation.get("apropriado"),
                credit_not_appropriable=(
                    self._number(appropriation.get("inapropriavel"))
                    + self._number(appropriation.get("prescrito"))
                ),
                credit_suspended=appropriation.get("suspenso"),
            )

    def _absorb_denied(self, period, buckets, vat_by_key):
        denied = period.divergence_ids.filtered(
            lambda divergence: (
                divergence.divergence_type == DIVERGENCE_CREDIT_DENIED
                and divergence.line_type == LINE_CREDIT
            )
        )
        for divergence in denied:
            document = divergence.document_id or divergence.line_id.document_id
            partner = document.partner_id
            tax_id = self._tax_id(partner.vat) or vat_by_key.get(
                divergence.document_key
            )
            key = self._supplier_key(partner, tax_id or "", divergence.document_key)
            self._add(
                buckets,
                key,
                partner,
                credit_denied=divergence.local_value,
            )

    def _absorb_inbound(self, period, buckets):
        for line in period._local_document_lines([LINE_CREDIT]):
            document = line.document_id
            partner = document.partner_id
            key = self._supplier_key(partner, "", document.document_key)
            self._add(buckets, key, partner, inbound_cbs=line.cbs_value)

    def _add(self, buckets, key, partner, **amounts):
        if not key:
            return
        bucket = buckets.setdefault(key, self._empty_bucket())
        accepted = self._accepted_partner(key, partner)
        if accepted and not bucket["partner"]:
            bucket["partner"] = accepted
        if not key.startswith(("partner:", "document:")):
            bucket["tax_id"] = key
        for name, amount in amounts.items():
            bucket[name] += self._number(amount)

    def _accepted_partner(self, key, partner):
        if not partner:
            return self.env["res.partner"]
        if key.startswith("partner:"):
            return partner
        tax_id = self._tax_id(partner.vat)
        if tax_id and tax_id == key:
            return partner
        if key.startswith("document:") and not tax_id:
            return partner
        return self.env["res.partner"]

    def _empty_bucket(self):
        bucket = {"partner": self.env["res.partner"], "tax_id": ""}
        bucket.update({name: 0.0 for name in AMOUNT_FIELDS})
        return bucket

    def _partner_by_tax_id(self, company, tax_id):
        if not tax_id:
            return self.env["res.partner"]
        partners = self.env["res.partner"].search(
            [
                ("cnpj_cpf_stripped", "=", tax_id),
                "|",
                ("company_id", "=", False),
                ("company_id", "=", company.id),
            ]
        )
        companies = partners.filtered("is_company") or partners
        return companies.sorted("id")[:1]

    def _rounded_amounts(self, period, bucket):
        currency = period.company_id.currency_id
        rounded = {}
        for name in AMOUNT_FIELDS:
            amount = bucket[name]
            rounded[name] = currency.round(amount) if currency else amount
        return rounded

    @staticmethod
    def _has_signal(amounts, tolerance):
        return any(amounts[name] > tolerance for name in AMOUNT_FIELDS)

    @staticmethod
    def _credit_status(amounts, tolerance):
        appropriated = amounts["credit_appropriated"]
        denied = amounts["credit_not_appropriable"] + amounts["credit_denied"]
        if appropriated > tolerance and denied > tolerance:
            return CREDIT_PARTIAL
        if appropriated > tolerance:
            return CREDIT_TAKES
        if denied > tolerance:
            return CREDIT_NONE
        return CREDIT_UNKNOWN

    @staticmethod
    def _collection_status(amounts, tolerance):
        if amounts["rad_paid"] > tolerance:
            return COLLECTION_WE_PAY
        if amounts["inbound_cbs"] > tolerance:
            return COLLECTION_SUPPLIER
        return COLLECTION_UNKNOWN

    def _supplier_key(self, partner, tax_id, document_key):
        tax_id = tax_id or self._tax_id(partner.vat if partner else "")
        if tax_id:
            return tax_id
        if partner:
            return f"partner:{partner.id}"
        if document_key:
            return f"document:{document_key}"
        return False

    @staticmethod
    def _appropriation(line):
        detail = line.value_detail if isinstance(line.value_detail, dict) else {}
        appropriation = detail.get("apropriacao") or {}
        if not isinstance(appropriation, dict):
            return {}
        return appropriation

    @staticmethod
    def _tax_id(value):
        return "".join(char for char in (value or "") if char.isalnum()).upper()

    @staticmethod
    def _number(value):
        try:
            return float(value or 0.0)
        except (TypeError, ValueError):
            return 0.0
