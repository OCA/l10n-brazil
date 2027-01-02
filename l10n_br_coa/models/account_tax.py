# Copyright (C) 2020 - TODAY Renato Lima - Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import _, api, models
from odoo.exceptions import ValidationError
from odoo.tools import float_compare


class AccountTax(models.Model):
    _name = "account.tax"
    _inherit = ["account.tax.mixin", "account.tax"]

    @api.constrains(
        "invoice_repartition_line_ids",
        "refund_repartition_line_ids",
        "repartition_line_ids",
    )
    def _validate_repartition_lines(self):
        # Core always requires the positive-factor tax repartition lines to
        # sum to 100%, even when a negative-factor line already covers the
        # whole base. A withholding/deductible tax has no positive line by
        # design (it only ever carries the negative -100 line), so it can
        # never satisfy that rule: validate those separately instead.
        withholding_taxes = self.filtered(
            lambda tax: (tax.deductible or tax.withholdable)
            and not tax.invoice_repartition_line_ids.filtered(
                lambda line: line.repartition_type == "tax" and line.factor > 0.0
            )
        )
        super(AccountTax, self - withholding_taxes)._validate_repartition_lines()
        for tax in withholding_taxes:
            tax._validate_withholding_repartition_lines()
        return None

    def _validate_withholding_repartition_lines(self):
        self.ensure_one()
        invoice_lines = self.invoice_repartition_line_ids.sorted(
            lambda line: (line.sequence, line.id)
        )
        refund_lines = self.refund_repartition_line_ids.sorted(
            lambda line: (line.sequence, line.id)
        )
        self._check_repartition_lines(invoice_lines)
        self._check_repartition_lines(refund_lines)
        if len(invoice_lines) != len(refund_lines):
            raise ValidationError(
                _(
                    "Invoice and credit note distribution should have the "
                    "same number of lines."
                )
            )
        for inv_line, ref_line in zip(invoice_lines, refund_lines, strict=False):
            if (
                inv_line.repartition_type != ref_line.repartition_type
                or inv_line.factor_percent != ref_line.factor_percent
            ):
                raise ValidationError(
                    _(
                        "Invoice and credit note distribution should match "
                        "(same percentages, in the same order)."
                    )
                )
        tax_reps = invoice_lines.filtered(lambda line: line.repartition_type == "tax")
        total_neg_factor = sum(tax_reps.mapped("factor"))
        if float_compare(total_neg_factor, -1.0, precision_digits=2):
            raise ValidationError(
                _(
                    "Invoice and credit note distribution should have a "
                    "total factor (-) equals to 100."
                )
            )

    @api.model
    def _distribute_delta_amount_smoothly(
        self, precision_digits, delta_amount, target_factors
    ):
        # A withholding or deductible tax carries a single tax repartition line
        # with a negative factor, so the regular branch of
        # _add_accounting_data_to_base_line_tax_details, which keeps only
        # factors >= 0, hands over an empty list while the delta still holds the
        # whole tax amount. Distributing it then indexes an empty list. There is
        # no repartition line to carry the delta: the reverse charge branch is
        # the one that books these taxes.
        if not target_factors:
            return []
        return super()._distribute_delta_amount_smoothly(
            precision_digits, delta_amount, target_factors
        )

    def _update_repartition_lines(self, account_id, refund_account_id):
        for tax in self:
            # Ensure repartition lines are created (trigger computed fields)
            # In Odoo 18, these are computed fields that may not be triggered yet
            if not tax.invoice_repartition_line_ids:
                tax._compute_invoice_repartition_line_ids()
            if not tax.refund_repartition_line_ids:
                tax._compute_refund_repartition_line_ids()

            # Flush to ensure repartition lines are persisted before filtering
            tax.flush_recordset(
                ["invoice_repartition_line_ids", "refund_repartition_line_ids"]
            )

            invoice_repartion_line = tax.invoice_repartition_line_ids.filtered(
                lambda line: line.repartition_type == "tax"
            )
            if invoice_repartion_line:
                invoice_repartion_line.account_id = account_id
                invoice_repartion_line.factor_percent = (
                    -100 if tax.deductible or tax.withholdable else 100
                )

            refund_repartition_line = tax.refund_repartition_line_ids.filtered(
                lambda line: line.repartition_type == "tax"
            )
            if refund_repartition_line:
                # The factor follows the invoice line whether or not there is a
                # refund account: core requires both distributions to match.
                if refund_account_id:
                    refund_repartition_line.account_id = refund_account_id
                refund_repartition_line.factor_percent = (
                    -100 if tax.deductible or tax.withholdable else 100
                )
