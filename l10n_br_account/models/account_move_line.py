# Copyright (C) 2009 - TODAY Renato Lima - Akretion
# Copyright (C) 2019 - TODAY Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import logging
from contextlib import contextmanager

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.fields import Command
from odoo.tools import float_compare, frozendict

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    FISCAL_TAX_ID_FIELDS,
    TAX_VALUE_FIELD_NAMES,
)

_logger = logging.getLogger(__name__)
_TAX_RECOMPUTE_LOG_FIELDS = sorted(
    TAX_VALUE_FIELD_NAMES
    | {name.removesuffix("_tax_id") + "_base" for name in FISCAL_TAX_ID_FIELDS}
)


class AccountMoveLine(models.Model):
    _name = "account.move.line"
    _fiscal_decorator_model = "l10n_br_fiscal.document.line"
    _inherit = [
        _name,
        "l10n_br_account.decorator.mixin",
        "l10n_br_fiscal.report.filter.mixin",
    ]
    _inherits = {_fiscal_decorator_model: "fiscal_document_line_id"}

    @api.model
    def default_get(self, fields_list):
        defaults = super().default_get(fields_list)
        if "document_id" not in defaults and self.env.context.get(
            "default_document_id"
        ):
            defaults["document_id"] = self.env.context["default_document_id"]
        return defaults

    fiscal_document_line_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document.line",
        string="Fiscal Document Line",
        copy=False,
        ondelete="cascade",
        index="btree_not_null",
    )

    document_type_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document.type",
        related="move_id.document_type_id",
        string="Fiscal Document Type",
    )

    discount = fields.Float(
        compute="_compute_discounts",
        store=True,
    )

    # The taxes come from the fiscal line. Computing them before the invoice
    # line is created runs the tax mapping on a copy of the fiscal line that
    # is thrown away, and the creation of the fiscal line runs it again.
    tax_ids = fields.Many2many(precompute=False)

    payment_term_number = fields.Char(
        help="Stores the installment number in the format 'current-total'. "
        "For example, '1-3' for the first of three installments, '2-3' for the second,"
        " and '3-3' for the last installment.",
    )

    # forcing store=True for these fields makes it easier to plug in SQL bill
    # reconciliation and makes it compatible with the
    # stock_picking_bill_matching module for instance.
    partner_order = fields.Char(
        related="fiscal_document_line_id.partner_order", store=True
    )
    partner_order_line = fields.Char(
        related="fiscal_document_line_id.partner_order_line", store=True
    )

    @api.model
    def _get_bill_matching_reference_sql(self, alias):
        """Duck-typing hook picked up dynamically by stock_picking_bill_matching.

        The `alias` argument (e.g. 'aml' or 'sm') is passed by the SQL view
        builder. Lives here (and not in l10n_br_purchase_stock) so the vendor
        bill side carries a reference whenever the localization is installed,
        with or without purchase/stock.

        The item part is normalized numerically so that references with
        different zero-padding ('P00015-1' vs 'P00015-001') still reconcile;
        both parts are trimmed and truncated to the fiscal field sizes
        (partner_order is a Char(32), partner_order_line a Char(6)) so the
        expression matches what the ORM actually stored. Keep it aligned
        with the stock.move side in l10n_br_purchase_stock.
        """
        item = (
            f"COALESCE(NULLIF(REGEXP_REPLACE("
            f"BTRIM(LEFT(COALESCE({alias}.partner_order_line, ''), 6)), "
            f"'[^0-9]', '', 'g'), '')::int::varchar, "
            f"NULLIF(BTRIM(LEFT(COALESCE({alias}.partner_order_line, ''), 6)), ''), "
            f"'')"
        )
        return (
            f"NULLIF(BTRIM(LEFT(COALESCE({alias}.partner_order, ''), 32)) "
            f"|| '-' || {item}, '-')"
        )

    # -------------------------------------------------------------------------
    # SHADOWED FIELDS SYNC
    # These fields have the same name in account.move.line
    # and l10n_br_fiscal.document.line. So they wouldn't get updated
    # by the _inherits system. An alternative would be changing their name
    # in l10n_br_fiscal but that would make the code unreadable and fiscal mixin
    # methods would fail to do what we expect from them in the Odoo objects.
    # -------------------------------------------------------------------------

    name = fields.Char(inverse="_inverse_name")
    quantity = fields.Float(inverse="_inverse_quantity")
    price_unit = fields.Float(inverse="_inverse_price_unit")
    product_uom_id = fields.Many2one(inverse="_inverse_product_uom_id")

    # _inherits brings the fields of the fiscal line, not its methods
    def _get_report_product_code(self):
        self.ensure_one()
        line = self.fiscal_document_line_id
        return line._get_report_product_code() if line else ""

    def _get_report_fiscal_details(self):
        self.ensure_one()
        line = self.fiscal_document_line_id
        return line._get_report_fiscal_details() if line else ""

    @api.onchange("product_id")
    def _inverse_product_id(self):
        for line in self:
            # we use proxy_product_id to avoid triggering _compute_product_fiscal_fields
            # which would erase custom values such as custom ncm_id
            line.proxy_product_id = line.product_id
        return super()._inverse_product_id()

    @api.onchange("name")
    def _inverse_name(self):
        for line in self:
            line.proxy_name = line.name

    @api.onchange("quantity")
    def _inverse_quantity(self):
        for line in self:
            line.proxy_quantity = line.quantity

    @api.onchange("price_unit")
    def _inverse_price_unit(self):
        for line in self:
            line.proxy_price_unit = line.price_unit

    @api.onchange("product_uom_id")
    def _inverse_product_uom_id(self):
        for line in self:
            line.uom_id = line.product_uom_id

    @api.depends(
        "quantity",
        "price_unit",
        "discount_value",
    )
    def _compute_discounts(self):
        for line in self:
            line.discount = (line.discount_value * 100) / (
                line.quantity * line.price_unit or 1
            )

    @api.depends("product_id", "payment_term_number", "move_id.document_number")
    def _compute_name(self):
        """
        Override to set 'name' with 'document_number/payment_term_number' for
        payment term lines. For other lines, it calls the superclass method.
        """
        payment_term_lines = self.filtered(
            lambda line: (
                line.display_type == "payment_term"
                and line.document_type_id
                and line.move_id.document_number
                and line.payment_term_number
            )
        )
        for line in payment_term_lines:
            # set label for payment term lines. Ex: '0001/1-3'
            line.name = f"{line.move_id.document_number}/{line.payment_term_number}"

        other_lines = self - payment_term_lines
        if other_lines:
            return super()._compute_name()
        return True

    @api.model
    def _sync_proxy_fields_vals(self, vals):
        if "proxy_quantity" not in vals and "quantity" in vals:
            vals["proxy_quantity"] = vals["quantity"]
        if "proxy_price_unit" not in vals and "price_unit" in vals:
            vals["proxy_price_unit"] = vals["price_unit"]
        if "proxy_name" not in vals and "name" in vals:
            vals["proxy_name"] = vals["name"]
        if "proxy_product_id" not in vals and "product_id" in vals:
            vals["proxy_product_id"] = vals["product_id"]

    def write(self, values):
        self._sync_proxy_fields_vals(values)
        res = super().write(values)
        return res

    @api.model_create_multi
    def create(self, vals_list):
        # Build the set of fiscal fields that _compute_tax_fields can reset,
        # so we can save and restore manually-set values after the forced recompute.
        mixin_fields = self.env["l10n_br_fiscal.document.line.mixin"]._fields
        recompute_fields = {
            f for f, v in mixin_fields.items() if v.compute == "_compute_tax_fields"
        } | set(FISCAL_TAX_ID_FIELDS)
        # Save manually-set tax fields from the original vals before any modification
        manual_tax_vals = {}
        for i, values in enumerate(vals_list):
            saved = {f: values[f] for f in recompute_fields if f in values}
            if saved:
                manual_tax_vals[i] = saved
            self._sync_proxy_fields_vals(values)
            if values.get("fiscal_document_line_id"):
                continue

            move_id = self.env["account.move"].browse(values["move_id"])
            fiscal_doc = move_id.fiscal_document_id
            if not fiscal_doc:
                continue
            values["document_id"] = fiscal_doc.id or fiscal_doc
        # This reordering bellow is crucial to ensure accurate linkage between
        # account.move.line (aml) and the fiscal document line. In the fiscal create a
        # fiscal document line, leaving only those that should be created. Proper
        # ordering is essential as mismatches between the order of amls and the
        # manipulated vals_list of fiscal documents can lead to incorrect linkages.
        # For example, if vals_list[0] in amls does not match vals_list[0] in the
        # fiscal document (which is a manipulated vals_list), it results in erroneous
        # associations.

        # Add index to each dictionary in vals_list
        indexed_vals_list = [(idx, val) for idx, val in enumerate(vals_list)]

        # Reorder vals_list so lines with fiscal_operation_line_id will
        # be created first
        sorted_indexed_vals_list = sorted(
            indexed_vals_list,
            key=lambda x: not x[1].get("fiscal_operation_line_id"),
        )
        original_indexes = [idx for idx, _ in sorted_indexed_vals_list]
        vals_list = [val for _, val in sorted_indexed_vals_list]

        # Create the records
        result = super().create(vals_list)

        # Initialize the inverted index list with the same length as the original list
        inverted_index = [0] * len(original_indexes)

        # Iterate over the original_indexes list and fill the inverted_index list
        #  accordingly
        for i, val in enumerate(original_indexes):
            inverted_index[val] = i

        # Re-order the result according to the initial vals_list order
        sorted_result = self.env["account.move.line"]
        for idx in inverted_index:
            sorted_result |= result[idx]

        # Force recompute of fiscal taxes to ensure they pick up the correct company_id
        # which depends on document_id (linked above)
        sorted_result.mapped("fiscal_document_line_id")._compute_fiscal_tax_ids()

        # Restore manually-set tax fields that the recompute above may have overwritten.
        # The recompute resets all tax fields (via _compute_tax_fields null_mask), so we
        # need to re-apply values that were explicitly provided in the creation vals.
        # IMPORTANT: write tax ID fields first, then amount/base fields. The
        # document.line write() override calls _update_fiscal_tax_ids() when
        # FISCAL_TAX_ID_FIELDS change, which triggers _compute_tax_fields and resets
        # all amount fields. By writing amounts LAST, they survive that recompute.
        for i, line in enumerate(sorted_result):
            if i not in manual_tax_vals:
                continue
            fiscal_line = line.fiscal_document_line_id
            if not fiscal_line:
                continue
            saved = manual_tax_vals[i]
            tax_id_vals = {f: v for f, v in saved.items() if f in FISCAL_TAX_ID_FIELDS}
            amount_vals = {
                f: v for f, v in saved.items() if f not in FISCAL_TAX_ID_FIELDS
            }
            if tax_id_vals:
                fiscal_line.write(tax_id_vals)
            if amount_vals:
                fiscal_line.write(amount_vals)

        # Must run before account.move.create syncs the invoice lines again.
        sorted_result._mark_stale_fiscal_taxes_for_recompute()
        return sorted_result

    def _lines_from_source_document(self):
        """Lines created from a sale or purchase order line.

        Those fields come from modules l10n_br_account does not depend on.
        """
        link_fields = [
            name
            for name in ("purchase_line_id", "sale_line_ids")
            if name in self._fields
        ]
        if not link_fields:
            return self.browse()
        return self.filtered(lambda line: any(line[name] for name in link_fields))

    def _fiscal_recompute_sources(self):
        self.ensure_one()
        name = (
            "sale_line_ids"
            if self.move_id.move_type == "out_invoice"
            else "purchase_line_id"
        )
        return self[name] if name in self._fields else False

    def _fiscal_recompute_log_snapshot(self, fallback):
        """Read audit values only for possible warnings or enabled debug logs."""
        if not (
            _logger.isEnabledFor(logging.WARNING) or _logger.isEnabledFor(logging.DEBUG)
        ):
            return None
        sources = self._fiscal_recompute_sources()
        if not sources:
            return None
        comparable = all(
            source.uom_id.category_id == self.product_uom_id.category_id
            and source.currency_id == self.currency_id
            for source in sources
        )
        full = comparable and not float_compare(
            sum(
                source.uom_id._compute_quantity(
                    source.quantity, self.product_uom_id, round=False
                )
                for source in sources
            ),
            self.quantity,
            precision_digits=10,
        )
        if not (
            fallback
            or (full and len(sources) == 1)
            or _logger.isEnabledFor(logging.DEBUG)
        ):
            return None
        names = [
            name
            for name in _TAX_RECOMPUTE_LOG_FIELDS
            if name in self._fields
            and all(name in source._fields for source in sources)
        ]
        return {
            "fallback": fallback,
            "full_single_source": full and len(sources) == 1,
            "sources": [
                {
                    "model": source._name,
                    "line_id": source.id,
                    "order_id": source.order_id.id,
                    "quantity": source.quantity,
                    "fiscal_quantity": source.fiscal_quantity,
                    "uom_id": source.uom_id.id,
                    "uot_id": source.uot_id.id,
                    "currency": source.currency_id.name,
                    "taxes": {
                        name: source.currency_id.round(source[name]) for name in names
                    },
                }
                for source in sources
            ],
            "source_amounts": {
                name: sum(source[name] for source in sources) for name in names
            }
            if comparable
            else {},
            "before": {name: self[name] for name in names},
            "fiscal_quantity_before": self.fiscal_quantity,
        }

    def _fiscal_recompute_log_differences(self, before, after):
        return {
            name: (self.currency_id.round(value), self.currency_id.round(after[name]))
            for name, value in before.items()
            if self.currency_id.compare_amounts(value, after[name])
        }

    def _log_fiscal_recompute(self, snapshot):
        after = {name: self[name] for name in snapshot["before"]}
        source_changes = self._fiscal_recompute_log_differences(
            snapshot["source_amounts"], after
        )
        prepared_changes = self._fiscal_recompute_log_differences(
            snapshot["before"], after
        )
        if snapshot["fallback"]:
            level, reason = logging.WARNING, "source_conversion_not_applied"
        elif snapshot["full_single_source"] and source_changes:
            level, reason = logging.WARNING, "source_tax_values_changed"
        elif (
            source_changes
            or prepared_changes
            or snapshot["fiscal_quantity_before"] != self.fiscal_quantity
        ):
            level, reason = logging.DEBUG, "partial_or_grouped_recompute"
        else:
            return
        if not _logger.isEnabledFor(level):
            return
        _logger.log(
            level,
            "Fiscal recompute %(reason)s: invoice=%(move_id)s line=%(line_id)s "
            "currency=%(currency)s sources=%(sources)s quantity=%(quantity)s "
            "uom=%(uom_id)s uot=%(uot_id)s "
            "fiscal_quantity_before=%(fiscal_quantity_before)s "
            "fiscal_quantity_after=%(fiscal_quantity_after)s "
            "before=%(before)s after=%(after)s",
            {
                "reason": reason,
                "move_id": self.move_id.id,
                "line_id": self.id,
                "currency": self.currency_id.name,
                "sources": snapshot["sources"],
                "quantity": self.quantity,
                "uom_id": self.product_uom_id.id,
                "uot_id": self.uot_id.id,
                "fiscal_quantity_before": snapshot["fiscal_quantity_before"],
                "fiscal_quantity_after": self.fiscal_quantity,
                "before": {
                    name: self.currency_id.round(value)
                    for name, value in snapshot["before"].items()
                },
                "after": {
                    name: self.currency_id.round(value) for name, value in after.items()
                },
            },
        )

    def _source_fiscal_quantity(self):
        """Scale the source conversion to the invoiced commercial quantity."""
        self.ensure_one()
        sources = self._fiscal_recompute_sources()
        if not sources:
            return None
        ratios = []
        for source in sources:
            if (
                "fiscal_quantity" not in source._fields
                or not source.quantity
                or not source.fiscal_quantity
            ):
                return None
            quantity = source.uom_id._compute_quantity(
                source.quantity, self.product_uom_id, round=False
            )
            fiscal_quantity = source.fiscal_quantity
            if source.uot_id and self.uot_id and source.uot_id != self.uot_id:
                if source.uot_id.category_id != self.uot_id.category_id:
                    return None
                fiscal_quantity = source.uot_id._compute_quantity(
                    fiscal_quantity, self.uot_id, round=False
                )
            ratio = fiscal_quantity / quantity
            if ratios and float_compare(ratio, ratios[0], precision_digits=10):
                raise UserError(
                    _(
                        "Source order lines with different fiscal conversions "
                        "cannot be grouped into one invoice line."
                    )
                )
            ratios.append(ratio)
        return self.quantity * ratios[0]

    def _mark_stale_fiscal_taxes_for_recompute(self):
        """Recompute the tax values copied from the source document.

        They are stored computes with readonly=False, so the values given at
        create() are kept even when the invoiced quantity is not the one they
        were calculated on.
        """
        stale = self.filtered(
            lambda line: line.display_type == "product"
            # Refunds and imported documents keep the values they came with.
            and line.move_id.move_type in ("in_invoice", "out_invoice")
            and line.move_id.fiscal_operation_id
            and line.fiscal_document_line_id
            and not line.fiscal_document_line_id._is_imported()
        )._lines_from_source_document()
        snapshots = {}
        for line in stale:
            fiscal_quantity = line._source_fiscal_quantity()
            snapshot = line._fiscal_recompute_log_snapshot(fiscal_quantity is None)
            if snapshot:
                snapshots[line.id] = snapshot
            if fiscal_quantity is not None:
                line.fiscal_document_line_id.fiscal_quantity = fiscal_quantity
        if stale:
            # Recompute taxes without replacing the source unit conversion.
            stale.fiscal_document_line_id.modified(["fiscal_quantity"])
        for line in stale:
            if line.id in snapshots:
                line._log_fiscal_recompute(snapshots[line.id])

    def copy_data(self, default=None):
        res = super().copy_data(default=default)
        for line, values in zip(self, res, strict=False):
            if not values.get("fiscal_operation_id"):
                values["fiscal_operation_id"] = line.fiscal_operation_id.id
            if not values.get("fiscal_operation_line_id"):
                values["fiscal_operation_line_id"] = line.fiscal_operation_line_id.id
        return res

    def unlink(self):
        to_unlink = self.exists().fiscal_document_line_id
        result = super().unlink()
        to_unlink.unlink()

        return result

    def _fiscal_unsigned_amount_currency(self):
        self.ensure_one()
        # `deductible_taxes` is company dependent, so reading it off the
        # operation as it comes answers for whatever company sits in the
        # environment. The answer has to follow the company of the move:
        # otherwise the same line takes the deductible taxes out of its
        # base or not depending on which company the user has selected.
        operation = self.move_id.fiscal_operation_id.with_company(self.company_id)
        if self.cfop_id and not self.cfop_id.finance_move:
            # With no account tax there is no tax line to compensate; and with
            # deductible taxes the (100% / -100%) pair of tax lines cancels
            # itself out. In both cases the product line posts nothing.
            if operation.deductible_taxes or not self.tax_ids:
                return 0
            return -(
                self.amount_tax_included
                + self.amount_tax_not_included
                - self.amount_tax_withholding
            )
        amount_total = self.fiscal_amount_total + self.amount_tax_withholding
        if operation.deductible_taxes:
            return amount_total
        if not self.tax_ids:
            return self.currency_id.round(amount_total)
        return self.currency_id.round(
            amount_total - self.amount_tax_included - self.amount_tax_not_included
        )

    @contextmanager
    def _sync_invoice(self, container):
        """
        Almost the same as the super method from the account module.
        The changes are after the comment "# BRAZIL CASE:"
        WARNING: sadly it seems we may not be able to call the super method...
        """
        if container["records"].env.context.get("skip_invoice_line_sync"):
            yield
            return  # avoid infinite recursion

        def existing():
            return {
                line: {
                    "amount_currency": line.currency_id.round(line.amount_currency),
                    "balance": line.company_id.currency_id.round(line.balance),
                    "currency_rate": line.currency_rate,
                    "price_subtotal": line.currency_id.round(line.price_subtotal),
                    "move_type": line.move_id.move_type,
                }
                for line in container["records"]
                .with_context(
                    skip_invoice_line_sync=True,
                )
                .filtered(lambda line: line.move_id.is_invoice(True))
            }

        def changed(fname):
            return line not in before or before[line][fname] != after[line][fname]

        before = existing()
        yield
        after = existing()
        for line in after:
            if (
                line.display_type == "product"
                and not self.env.is_protected(self._fields["amount_currency"], line)
                and (not changed("amount_currency") or line not in before)
            ):
                if not line.move_id.fiscal_operation_id:
                    unsigned_amount_currency = line.currency_id.round(
                        line.price_subtotal
                    )
                else:  # BRAZIL CASE:
                    unsigned_amount_currency = line._fiscal_unsigned_amount_currency()

                amount_currency = unsigned_amount_currency * line.move_id.direction_sign

                if line.amount_currency != amount_currency or line not in before:
                    line.amount_currency = amount_currency
                if line.currency_id == line.company_id.currency_id:
                    line.balance = amount_currency

        after = existing()
        for line in after:
            if (
                (
                    changed("amount_currency")
                    or changed("currency_rate")
                    or changed("move_type")
                )
                and not self.env.is_protected(self._fields["balance"], line)
                and (
                    not changed("balance") or (line not in before and not line.balance)
                )
            ):
                balance = line.company_id.currency_id.round(
                    line.amount_currency / line.currency_rate
                )
                line.balance = balance

        # Since this method is called during the sync,
        # inside of `create`/`write`, these fields
        # already have been computed and marked as so.
        # But this method should re-trigger it since
        # it changes the dependencies.
        self.env.add_to_compute(self._fields["debit"], container["records"])
        self.env.add_to_compute(self._fields["credit"], container["records"])

    @api.depends(
        "quantity",
        "discount",
        "price_unit",
        "tax_ids",
        "currency_id",
        "discount",
        "fiscal_tax_ids",
        "fiscal_operation_line_id",
        "cfop_id",
        "ncm_id",
        "nbs_id",
        "nbm_id",
        "cest_id",
        "discount_value",
        "insurance_value",
        "other_value",
        "ii_customhouse_charges",
        "freight_value",
        "fiscal_price",
        "fiscal_quantity",
        "uot_id",
        "icms_origin",
        "ind_final",
        "icms_relief_value",
        "icms_relief_type",
    )
    def _compute_totals(self):
        """
        Overriden to pass all the Brazilian parameters we need
        to the account.tax#compute_all method.
        """
        if not self.move_id.fiscal_operation_id:
            result = super()._compute_totals()
            return result

        for line in self:
            if line.display_type != "product":
                continue  # handled in super method

            line_discount_price_unit = line.price_unit * (1 - (line.discount / 100.0))

            # Compute 'price_total'.
            if line.tax_ids:
                taxes_res = line.tax_ids._origin.with_context().compute_all(
                    line_discount_price_unit,
                    currency=line.currency_id,
                    quantity=line.quantity,
                    product=line.product_id,
                    partner=line.partner_id,
                    is_refund=line.move_type in ("out_refund", "in_refund"),
                    handle_price_include=True,  # sure?
                    fiscal_taxes=line.fiscal_document_line_id.fiscal_tax_ids,
                    operation_line=line.fiscal_operation_line_id,
                    cfop=line.cfop_id or None,
                    ncm=line.ncm_id,
                    nbs=line.nbs_id,
                    nbm=line.nbm_id,
                    cest=line.cest_id,
                    discount_value=line.discount_value,
                    insurance_value=line.insurance_value,
                    other_value=line.other_value,
                    ii_customhouse_charges=line.ii_customhouse_charges,
                    freight_value=line.freight_value,
                    fiscal_price=line.fiscal_price,
                    fiscal_quantity=line.fiscal_quantity,
                    uot_id=line.uot_id,
                    icms_origin=line.icms_origin,
                    ind_final=line.ind_final,
                )

                line.price_subtotal = taxes_res["total_excluded"]
                line.price_total = taxes_res["total_included"]

                line.price_total += (
                    line.insurance_value + line.other_value + line.freight_value
                )
                if line.icms_relief_type == "1":
                    line.price_total -= line.icms_relief_value
            else:
                # If no tax, just compute the total based on price_unit and quantity
                subtotal = line.quantity * line_discount_price_unit
                line.price_total = line.price_subtotal = subtotal

    # tax_domain -> (fiscal_value_field, fiscal_base_field)
    _IMPORTED_TAX_FIELD_MAP = {
        "icmsst": ("icmsst_value", "icmsst_base"),
        "icms": ("icms_value", "icms_base"),
        "ipi": ("ipi_value", "ipi_base"),
        "pis": ("pis_value", "pis_base"),
        "cofins": ("cofins_value", "cofins_base"),
        "issqn": ("issqn_value", "issqn_base"),
        "ii": ("ii_value", "ii_base"),
        "ibs": ("ibs_value", "ibs_base"),
        "cbs": ("cbs_value", "cbs_base"),
    }

    def _override_taxes_from_import(self, taxes, fiscal_line, sign):
        """Override compute_all tax amounts with the imported fiscal values.

        The account.tax -> Brazilian tax mapping comes from the fiscal
        tax group (``tax_group_id.fiscal_tax_group_id.tax_domain``), the
        same canonical link already used by the account.tax compute_all
        override.
        """
        for tax in taxes:
            repartition_line = self.env["account.tax.repartition.line"].browse(
                tax.get("tax_repartition_line_id") or []
            )
            acc_tax = (
                self.env["account.tax"].browse(tax.get("id") or [])
                or repartition_line.tax_id
            )
            fiscal_group = acc_tax.tax_group_id.fiscal_tax_group_id
            if fiscal_group.tax_withholding:
                # Clear withholding taxes: XML doesn't bring WH item per item
                tax["amount"] = 0.0
                tax["base"] = 0.0
                continue
            field_names = self._IMPORTED_TAX_FIELD_MAP.get(fiscal_group.tax_domain)
            if field_names:
                # compute_all returns one entry per tax repartition line:
                # each entry must carry only its share (factor) of the
                # imported tax value, otherwise taxes with more than one
                # repartition line would be counted multiple times.
                factor = repartition_line.factor if repartition_line else 1.0
                fiscal_value = getattr(fiscal_line, field_names[0]) or 0.0
                tax["amount"] = sign * fiscal_value * factor
                tax["base"] = sign * (getattr(fiscal_line, field_names[1]) or 0.0)

    # tax_domain -> (fiscal_value_field, fiscal_base_field)
    _IMPORTED_TAX_FIELD_MAP = {
        "icmsst": ("icmsst_value", "icmsst_base"),
        "icms": ("icms_value", "icms_base"),
        "ipi": ("ipi_value", "ipi_base"),
        "pis": ("pis_value", "pis_base"),
        "cofins": ("cofins_value", "cofins_base"),
        "issqn": ("issqn_value", "issqn_base"),
        "ii": ("ii_value", "ii_base"),
        "ibs": ("ibs_value", "ibs_base"),
        "cbs": ("cbs_value", "cbs_base"),
    }

    def _override_taxes_from_import(self, taxes, fiscal_line, sign):
        """Override compute_all tax amounts with the imported fiscal values.

        The account.tax -> Brazilian tax mapping comes from the fiscal
        tax group (``tax_group_id.fiscal_tax_group_id.tax_domain``), the
        same canonical link already used by the account.tax compute_all
        override.
        """
        for tax in taxes:
            acc_tax = self.env["account.tax"].browse(tax.get("id") or [])
            if not acc_tax and tax.get("tax_repartition_line_id"):
                acc_tax = (
                    self.env["account.tax.repartition.line"]
                    .browse(tax["tax_repartition_line_id"])
                    .tax_id
                )
            fiscal_group = acc_tax.tax_group_id.fiscal_tax_group_id
            if fiscal_group.tax_withholding:
                # Clear withholding taxes: XML doesn't bring WH item per item
                tax["amount"] = 0.0
                tax["base"] = 0.0
                continue
            field_names = self._IMPORTED_TAX_FIELD_MAP.get(fiscal_group.tax_domain)
            if field_names:
                tax["amount"] = sign * (getattr(fiscal_line, field_names[0]) or 0.0)
                tax["base"] = sign * (getattr(fiscal_line, field_names[1]) or 0.0)

    @api.depends(
        "tax_ids",
        "currency_id",
        "partner_id",
        "analytic_distribution",
        "balance",
        "partner_id",
        "move_id.partner_id",
        "price_unit",
        "fiscal_tax_ids",
        "fiscal_operation_line_id",
        "cfop_id",
        "ncm_id",
        "nbm_id",
        "nbs_id",
        "cest_id",
        "discount_value",
        "insurance_value",
        "other_value",
        "ii_customhouse_charges",
        "freight_value",
        "fiscal_price",
        "fiscal_quantity",
        "uot_id",
        "icms_origin",
        "ind_final",
        "fiscal_document_line_id",
        "fiscal_document_line_id.document_id.imported_document",
    )
    def _compute_all_tax(self):
        """
        Overriden to pass all the extra Brazilian parameters we need
        to the account.tax#compute_all method.
        """
        if not self.move_id.fiscal_operation_id:
            return super()._compute_all_tax()

        for line in self:
            sign = line.move_id.direction_sign
            if line.display_type == "tax":
                line.compute_all_tax = {}
                line.compute_all_tax_dirty = False
                continue
            if line.display_type == "product" and line.move_id.is_invoice(True):
                amount_currency = sign * line.price_unit * (1 - line.discount / 100)
                handle_price_include = True
                quantity = line.quantity
            else:
                amount_currency = line.amount_currency
                handle_price_include = False
                quantity = 1

            compute_all_currency = line.tax_ids.compute_all(
                amount_currency,
                currency=line.currency_id,
                quantity=quantity,
                product=line.product_id,
                partner=line.move_id.partner_id or line.partner_id,
                is_refund=line.is_refund,
                handle_price_include=handle_price_include,
                include_caba_tags=line.move_id.always_tax_exigible,
                fixed_multiplicator=sign,
                fiscal_taxes=line.fiscal_tax_ids,
                operation_line=line.fiscal_operation_line_id,
                cfop=line.cfop_id or None,
                ncm=line.ncm_id,
                nbs=line.nbs_id,
                nbm=line.nbm_id,
                cest=line.cest_id,
                discount_value=line.discount_value,
                insurance_value=line.insurance_value,
                other_value=line.other_value,
                ii_customhouse_charges=line.ii_customhouse_charges,
                freight_value=line.freight_value,
                fiscal_price=line.fiscal_price,
                fiscal_quantity=line.fiscal_quantity,
                uot_id=line.uot_id,
                icms_origin=line.icms_origin,
                ind_final=line.ind_final,
            )
            rate = (
                line.amount_currency / line.balance
                if (line.balance and line.amount_currency)
                else 1
            )
            line.compute_all_tax_dirty = True

            if (
                line.fiscal_document_line_id
                and line.fiscal_document_line_id.document_id.imported_document
            ):
                self._override_taxes_from_import(
                    compute_all_currency["taxes"],
                    line.fiscal_document_line_id,
                    sign,
                )

            line.compute_all_tax = {
                frozendict(
                    {
                        "tax_repartition_line_id": tax["tax_repartition_line_id"],
                        "group_tax_id": tax["group"] and tax["group"].id or False,
                        "account_id": tax["account_id"] or line.account_id.id,
                        "currency_id": line.currency_id.id,
                        "analytic_distribution": (
                            tax["analytic"] or not tax["use_in_tax_closing"]
                        )
                        and line.analytic_distribution,
                        "tax_ids": [Command.set(tax["tax_ids"])],
                        "tax_tag_ids": [Command.set(tax["tag_ids"])],
                        "partner_id": line.move_id.partner_id.id or line.partner_id.id,
                        "move_id": line.move_id.id,
                        # The key must be the same the tax line gets in
                        # ``tax_key`` (display_type "tax"), otherwise the dynamic
                        # lines sync never matches the existing tax lines and
                        # rewrites them in pairs, swapping account and label.
                        "display_type": (
                            line.display_type if line.display_type == "epd" else "tax"
                        ),
                    }
                ): {
                    "name": tax["name"]
                    + (" " + _("(Discount)") if line.display_type == "epd" else ""),
                    "balance": tax["amount"] / rate,
                    "amount_currency": tax["amount"],
                    "tax_base_amount": tax["base"]
                    / rate
                    * (-1 if line.tax_tag_invert else 1),
                }
                for tax in compute_all_currency["taxes"]
                if tax["amount"]
            }
            if not line.tax_repartition_line_id:
                line.compute_all_tax[frozendict({"id": line.id})] = {
                    "tax_tag_ids": [Command.set(compute_all_currency["base_tags"])],
                }

    @api.onchange(
        "icms_base",
        "icms_percent",
        "icms_reduction",
        "icms_value",
        "icms_destination_base",
        "icms_origin_percent",
        "icms_destination_percent",
        "icms_sharing_percent",
        "icms_origin_value",
        "icms_tax_benefit_id",
    )
    def _onchange_icms_fields(self):
        if self.fiscal_document_line_id:
            self.fiscal_document_line_id._onchange_icms_fields()

    @api.onchange("tax_classification_id")
    def _onchange_tax_classification_id(self):
        if self.fiscal_document_line_id:
            self.fiscal_document_line_id._onchange_tax_classification_id()

    @api.onchange("icms_tax_id", "icmssn_tax_id")
    def _onchange_icms_tax_id(self):
        self.fiscal_document_line_id._clear_icms_cst_if_untaxed()

    @api.onchange(*FISCAL_TAX_ID_FIELDS)
    def _onchange_fiscal_taxes(self):
        taxes = self.env["l10n_br_fiscal.tax"]
        for fiscal_tax_field in FISCAL_TAX_ID_FIELDS:
            taxes |= self[fiscal_tax_field]

        for line in self:
            taxes_groups = line.fiscal_tax_ids.mapped("tax_domain")
            fiscal_taxes = line.fiscal_tax_ids.filtered(
                lambda ft, taxes_groups=taxes_groups: ft.tax_domain not in taxes_groups
            )
            line.fiscal_tax_ids = fiscal_taxes + taxes

    @api.depends(
        "product_id",
        "product_uom_id",
        "fiscal_tax_ids",
        "fiscal_operation_id",
    )
    def _compute_tax_ids(self):
        # Adding 'fiscal_tax_ids' as a dependency to ensure that the taxes
        # are recalculated when this field changes.
        return super()._compute_tax_ids()

    def _get_computed_taxes(self):
        """
        Override the native method to load taxes from the fiscal module.
        """
        self.ensure_one()

        # If no fiscal operation is defined, fallback to the default implementation.
        if not self.fiscal_operation_id:
            return super()._get_computed_taxes()

        # Determine the user type based on the document type.
        user_type = None
        if self.move_id.is_sale_document(include_receipts=True):
            user_type = "sale"
        elif self.move_id.is_purchase_document(include_receipts=True):
            user_type = "purchase"

        return self.fiscal_tax_ids.account_taxes(
            user_type=user_type,
            fiscal_operation=self.fiscal_operation_id,
            company=self.company_id,
        )

    @api.constrains("product_uom_id")
    def _check_product_uom_category_id(self):
        not_imported = self.filtered(
            lambda line: not line.fiscal_document_line_id._is_imported()
        )
        return super(AccountMoveLine, not_imported)._check_product_uom_category_id()

    @api.model
    def _get_total_for_tax_totals(self):
        return self.move_id.amount_total
