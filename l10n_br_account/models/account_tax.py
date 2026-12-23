# Copyright (C) 2009 - TODAY Renato Lima - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import api, fields, models

from odoo.addons.l10n_br_fiscal.constants.fiscal import FINAL_CUSTOMER_NO


class AccountTax(models.Model):
    _inherit = "account.tax"

    fiscal_tax_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.tax",
        related="tax_group_id.fiscal_tax_group_id.tax_ids",
        string="Fiscal Taxes",
    )

    def compute_all(
        self,
        price_unit,
        currency=None,
        quantity=1.0,
        product=None,
        partner=None,
        is_refund=False,
        handle_price_include=True,
        include_caba_tags=False,
        rounding_method=None,
        fixed_multiplicator=1,
        fiscal_taxes=None,
        operation_line=False,
        ncm=None,
        nbs=None,
        nbm=None,
        cest=None,
        cfop=None,
        discount_value=None,
        insurance_value=None,
        other_value=None,
        ii_customhouse_charges=None,
        freight_value=None,
        fiscal_price=None,
        fiscal_quantity=None,
        uot_id=None,
        icmssn_range=None,  # no longer used, kept for compatibility
        icms_origin=None,
        ind_final=FINAL_CUSTOMER_NO,
        imported_taxes=None,
    ):
        """Returns all information required to apply taxes
            (in self + their children in case of a tax goup).
            We consider the sequence of the parent for group of taxes.
                Eg. considering letters as taxes and alphabetic order
                as sequence :
                [G, B([A, D, F]), E, C] will be computed as [A, D, F, C, E, G]
        RETURN: {
            'total_excluded': 0.0,    # Total without taxes
            'total_included': 0.0,    # Total with taxes
            'taxes': [{               # One dict for each tax in self
                                      # and their children
                'id': int,
                'name': str,
                'amount': float,
                'sequence': int,
                'account_id': int,
                'refund_account_id': int,
                'analytic': boolean,
            }]
        }"""

        taxes_results = super().compute_all(
            price_unit,
            currency,
            quantity,
            product,
            partner,
            is_refund,
            handle_price_include,
            include_caba_tags,
            rounding_method,
        )

        if not fiscal_taxes:
            fiscal_taxes = self.env["l10n_br_fiscal.tax"]

        product = product or self.env["product.product"]

        if len(self) == 0:
            company = self.env.company
            if self.env.context.get("default_company_id") or self.env.context.get(
                "allowed_company_ids"
            ):
                company = self.env["res.company"].browse(
                    self.env.context.get("default_company_id")
                    or self.env.context.get("allowed_company_ids")[0]
                )
        else:
            company = self[0].company_id

        compute_kwargs = {
            "company": company,
            "partner": partner,
            "product": product,
            "price_unit": price_unit,
            "quantity": quantity,
            "uom_id": product.uom_id,
            "fiscal_price": fiscal_price or price_unit,
            "fiscal_quantity": fiscal_quantity or quantity,
            "uot_id": uot_id or product.uot_id,
            "ncm": ncm or product.ncm_id,
            "nbs": nbs or product.nbs_id,
            "nbm": nbm or product.nbm_id,
            "cest": cest or product.cest_id,
            "cfop": cfop,
            "discount_value": discount_value,
            "insurance_value": insurance_value,
            "other_value": other_value,
            "ii_customhouse_charges": ii_customhouse_charges,
            "freight_value": freight_value,
            "operation_line": operation_line,
            "icms_origin": icms_origin or product.icms_origin,
            "ind_final": ind_final,
        }

        if imported_taxes is None:
            fiscal_taxes_results = fiscal_taxes.compute_taxes(**compute_kwargs)
        else:
            # The file is authoritative for the taxes it declares; a
            # withholding tax selected on the line that the file does not
            # declare (the recipient defines it) is still computed by the
            # fiscal engine.
            missing_withholding = fiscal_taxes.filtered(
                lambda tax: tax.tax_group_id.tax_withholding
                and tax.tax_domain not in imported_taxes
            )
            engine_results = (
                missing_withholding.compute_taxes(**compute_kwargs)
                if missing_withholding
                else None
            )
            fiscal_taxes_results = self._prepare_imported_tax_results(
                imported_taxes, engine_results
            )

        taxes_results["amount_tax_included"] = fiscal_taxes_results["amount_included"]
        taxes_results["amount_tax_not_included"] = fiscal_taxes_results[
            "amount_not_included"
        ]
        taxes_results["amount_tax_withholding"] = fiscal_taxes_results[
            "amount_withholding"
        ]
        taxes_results["amount_estimate_tax"] = fiscal_taxes_results["estimate_tax"]

        sign = -1 if fixed_multiplicator < 0 else 1
        imported_mode = imported_taxes is not None

        account_taxes_by_id = {}
        account_taxes_by_domain = {}
        for tax in self:
            account_taxes_by_id[tax.id] = tax
            tax_domain = tax.tax_group_id.fiscal_tax_group_id.tax_domain
            account_taxes_by_domain[tax.id] = tax_domain

        if imported_mode:
            # The file is authoritative for the line totals: do not keep the
            # native computation done by super().compute_all().
            taxes_results["total_included"] = taxes_results["total_excluded"]

        total_included_tax_ids = set()

        for account_tax in taxes_results["taxes"]:
            tax = account_taxes_by_id.get(account_tax.get("id"))
            if not tax:
                continue
            fiscal_group = tax.tax_group_id.fiscal_tax_group_id
            fiscal_tax = fiscal_taxes_results["taxes"].get(
                account_taxes_by_domain.get(tax.id)
            )

            account_tax.update(
                {
                    "tax_group_id": tax.tax_group_id.id,
                    "deductible": tax.deductible,
                }
            )

            if not fiscal_tax:
                if imported_mode:
                    # No value in the file for this tax: clear the native
                    # computation instead of keeping an untrustworthy amount.
                    account_tax.update({"amount": 0.0, "base": 0.0})
                continue

            rep_line = self.env["account.tax.repartition.line"].browse(
                account_tax.get("tax_repartition_line_id") or []
            )
            rep_factor = rep_line.factor if rep_line else 1.0

            fiscal_base = fiscal_tax.get("base", 0.0)
            tax_sign = sign
            if fiscal_base < 0:
                tax_sign = -tax_sign
                fiscal_base = -fiscal_base

            if (
                not fiscal_tax.get("tax_include")
                and not fiscal_tax.get("tax_withholding")
                and not tax.deductible
                and tax.id not in total_included_tax_ids
            ):
                taxes_results["total_included"] += fiscal_tax.get("tax_value", 0.0)
                total_included_tax_ids.add(tax.id)

            account_tax.update(
                {
                    "id": account_tax.get("id"),
                    "name": fiscal_group.name,
                    "fiscal_name": fiscal_tax.get("name"),
                    # As in core compute_all, every repartition entry of a
                    # tax carries the raw (positive) base; only the amount
                    # follows the repartition line factor. This keeps the
                    # tax_base_amount of deductible and withholding taxes
                    # (-100% factor) positive instead of negating the base.
                    "base": fiscal_base * tax_sign,
                    "tax_include": fiscal_tax.get("tax_include"),
                    "amount": (
                        fiscal_tax.get("tax_value", 0.0) * rep_factor * tax_sign
                    ),
                    "fiscal_tax_id": fiscal_tax.get("fiscal_tax_id"),
                    "tax_withholding": fiscal_group.tax_withholding,
                }
            )

        return taxes_results

    @api.model
    def _prepare_imported_tax_results(self, imported_taxes, engine_results=None):
        """Build the fiscal tax results of an imported line from its file.

        The imported line already carries the tax values of the document:
        using them directly avoids recomputing (and overwriting) them with
        the fiscal engine. ``engine_results`` carries the taxes the file
        does not declare (a withholding tax added on the line), computed by
        the fiscal engine.
        """
        amount_included = amount_not_included = amount_withholding = 0.0
        taxes = dict(imported_taxes)
        if engine_results:
            taxes.update(engine_results["taxes"])
            amount_included += engine_results.get("amount_included", 0.0)
            amount_not_included += engine_results.get("amount_not_included", 0.0)
            amount_withholding += engine_results.get("amount_withholding", 0.0)
        for tax_values in imported_taxes.values():
            tax_value = tax_values.get("tax_value", 0.0)
            if tax_values.get("tax_withholding"):
                amount_withholding += tax_value
            elif tax_values.get("tax_include"):
                amount_included += tax_value
            else:
                amount_not_included += tax_value
        return {
            "amount_included": amount_included,
            "amount_not_included": amount_not_included,
            "amount_withholding": amount_withholding,
            "estimate_tax": 0.0,
            "taxes": taxes,
        }

    def _add_tax_details_in_base_line(self, base_line, company, rounding_method=None):
        """Override to inject Brazilian fiscal tax computation.

        In Odoo 18, this method replaces the old _compute_all_tax flow.
        It computes taxes and stores them in base_line['tax_details'].
        We override it to use the Brazilian tax engine when fiscal_operation_id
        is present on the record.
        """
        record = base_line.get("record")
        fiscal_line = (
            getattr(record, "fiscal_document_line_id", False) if record else False
        )
        is_imported = bool(fiscal_line and fiscal_line._is_imported())

        # Check if this is a Brazilian fiscal line
        if (
            record
            and hasattr(record, "fiscal_operation_id")
            and (record.fiscal_operation_id or is_imported)
        ):
            # Use Brazilian tax computation
            self._add_br_tax_details_in_base_line(base_line, company, rounding_method)
        else:
            # Use standard tax computation
            super()._add_tax_details_in_base_line(base_line, company, rounding_method)
        return None

    def _add_br_tax_details_in_base_line(
        self, base_line, company, rounding_method=None
    ):
        """Compute Brazilian taxes and add them to base_line['tax_details']."""
        record = base_line.get("record")
        if not record or not hasattr(record, "fiscal_tax_ids"):
            super()._add_tax_details_in_base_line(base_line, company, rounding_method)
            return

        # Check if we have valid Brazilian fiscal data
        if not record.exists():
            super()._add_tax_details_in_base_line(base_line, company, rounding_method)
            return

        fiscal_line = getattr(record, "fiscal_document_line_id", False)
        imported_taxes = fiscal_line._get_imported_tax_values() if fiscal_line else None
        if imported_taxes is None and (
            not record.fiscal_operation_id or not record.fiscal_operation_line_id
        ):
            super()._add_tax_details_in_base_line(base_line, company, rounding_method)
            return

        # First, compute standard tax details to get proper structure
        super()._add_tax_details_in_base_line(base_line, company, rounding_method)

        # Then override with Brazilian fiscal computation
        fiscal_taxes = record.fiscal_tax_ids
        if imported_taxes is None and not fiscal_taxes:
            return  # Keep standard computation

        rounding_method = rounding_method or company.tax_calculation_rounding_method
        price_unit_after_discount = base_line["price_unit"] * (
            1 - (base_line["discount"] / 100.0)
        )
        currency = base_line["currency_id"]
        rate = base_line.get("rate", 1.0)

        # Compute Brazilian fiscal taxes
        # Handle different tax field names:
        # tax_ids for account.move.line, tax_id for sale.order.line,
        # taxes_id for purchase.order.line
        tax_ids = (
            getattr(record, "tax_ids", None)
            or getattr(record, "tax_id", None)
            or getattr(record, "taxes_id", None)
        )
        if not tax_ids:
            return
        taxes_computation = tax_ids._origin.compute_all(
            price_unit=price_unit_after_discount,
            currency=currency,
            quantity=base_line["quantity"],
            product=base_line.get("product_id"),
            partner=base_line.get("partner_id"),
            is_refund=base_line.get("is_refund", False),
            handle_price_include=base_line.get("handle_price_include", True),
            include_caba_tags=False,
            rounding_method=rounding_method,
            fiscal_taxes=fiscal_taxes,
            operation_line=record.fiscal_operation_line_id,
            cfop=record.cfop_id or None,
            ncm=record.ncm_id,
            nbs=record.nbs_id,
            nbm=record.nbm_id,
            cest=record.cest_id,
            discount_value=record.discount_value,
            insurance_value=record.insurance_value,
            other_value=record.other_value,
            ii_customhouse_charges=record.ii_customhouse_charges,
            freight_value=record.freight_value,
            fiscal_price=record.fiscal_price,
            fiscal_quantity=record.fiscal_quantity,
            uot_id=record.uot_id,
            icmssn_range=record.icmssn_range_id,
            icms_origin=record.icms_origin,
            ind_final=record.ind_final,
            imported_taxes=imported_taxes,
        )

        # Override totals with Brazilian computation
        tax_details = base_line["tax_details"]

        tax_details["raw_total_excluded_currency"] = taxes_computation["total_excluded"]
        tax_details["raw_total_excluded"] = (
            taxes_computation["total_excluded"] / rate if rate else 0.0
        )
        tax_details["raw_total_included_currency"] = taxes_computation["total_included"]
        tax_details["raw_total_included"] = (
            taxes_computation["total_included"] / rate if rate else 0.0
        )

        if rounding_method == "round_per_line":
            tax_details["raw_total_excluded"] = company.currency_id.round(
                tax_details["raw_total_excluded"]
            )
            tax_details["raw_total_included"] = company.currency_id.round(
                tax_details["raw_total_included"]
            )

        # Override individual tax amounts if we have matching taxes
        br_taxes_by_id = {}
        for br_tax in taxes_computation["taxes"]:
            tax_id = br_tax["id"]
            if tax_id in br_taxes_by_id:
                br_taxes_by_id[tax_id]["amount"] += br_tax["amount"]
            else:
                br_taxes_by_id[tax_id] = {
                    "amount": br_tax["amount"],
                    "base": br_tax["base"],
                }
        for tax_data in tax_details["taxes_data"]:
            tax = tax_data["tax"]
            if tax.id in br_taxes_by_id:
                br_tax = br_taxes_by_id[tax.id]
                tax_data["tax_amount"] = br_tax["amount"]
                tax_data["base"] = br_tax["base"]
                tax_data["raw_tax_amount_currency"] = br_tax["amount"]
                tax_data["raw_tax_amount"] = br_tax["amount"] / rate if rate else 0.0
                tax_data["raw_base_amount_currency"] = br_tax["base"]
                tax_data["raw_base_amount"] = br_tax["base"] / rate if rate else 0.0

    @api.model
    def _get_tax_totals_summary(
        self, base_lines, currency, company, cash_rounding=None
    ):
        # [!] '_get_tax_totals_summary' is mirrored in account_tax.js on the
        # core side (see the docstring of the base method). This override is
        # Python-only, so any change here has no JS equivalent.
        res = super()._get_tax_totals_summary(
            base_lines, currency, company, cash_rounding
        )

        for base_line in base_lines:
            record = base_line.get("record")
            if record is not None and hasattr(record, "fiscal_operation_line_id"):
                amount_total = record._get_total_for_tax_totals()
                if amount_total is None:
                    # nothing to adjust: the standard total stands
                    break
                rate = base_line.get("rate") or 1.0

                delta_currency = amount_total - res["total_amount_currency"]
                if currency.is_zero(delta_currency):
                    break
                delta = company.currency_id.round(delta_currency / rate)

                res["base_amount_currency"] += delta_currency
                res["base_amount"] += delta
                for subtotal in res["subtotals"]:
                    subtotal["base_amount_currency"] += delta_currency
                    subtotal["base_amount"] += delta

                # The base amount was shifted by the Brazilian delta above, so
                # it no longer matches the (untouched) per tax group bases
                # used by super() to compute "same_tax_base": keep the
                # per-group bases visible in the widget instead of hiding them.
                res["same_tax_base"] = False

                cash_rounding_base_amount = res.get("cash_rounding_base_amount", 0.0)
                res["total_amount_currency"] = amount_total
                res["total_amount"] = (
                    res["base_amount"] + res["tax_amount"] + cash_rounding_base_amount
                )
                break

        self._set_fiscal_group_amounts(res, base_lines, company)
        return res

    @api.model
    def _set_fiscal_group_amounts(self, tax_totals, base_lines, company):
        """Show the fiscal values of the lines in the tax groups of tax_totals.

        The deductible account taxes cancel the normal ones in the standard
        tax group amounts, so the summary of the totals widget and of the reports
        would list the taxes as zero or negative. The real values live in the
        fiscal fields of the lines.
        """
        lines = [
            line
            for line in base_lines
            if line.get("record") is not None
            and hasattr(line["record"], "fiscal_operation_line_id")
        ]
        if not lines:
            return
        rate = lines[0].get("rate") or 1.0
        records = [line["record"] for line in lines]
        tax_groups = self.env["account.tax.group"]
        for subtotal in tax_totals["subtotals"]:
            for group in subtotal["tax_groups"]:
                fiscal_group = tax_groups.browse(group["id"]).fiscal_tax_group_id
                field_name = f"{fiscal_group.tax_domain}_value"
                if (
                    not fiscal_group
                    or fiscal_group.tax_withholding
                    or field_name not in records[0]._fields
                ):
                    continue
                amount = sum(record[field_name] for record in records)
                amount_company = company.currency_id.round(amount / rate)
                # keep base + taxes = total, as the delta above does
                for values in (tax_totals, subtotal):
                    for key, new, old in (
                        ("_currency", amount, group["tax_amount_currency"]),
                        ("", amount_company, group["tax_amount"]),
                    ):
                        values["tax_amount" + key] += new - old
                        values["base_amount" + key] -= new - old
                group["tax_amount_currency"] = amount
                group["tax_amount"] = amount_company

    @api.model
    def _distribute_delta_amount_smoothly(
        self, precision_digits, delta_amount, target_factors
    ):
        """Guard against empty target_factors.

        In Odoo 18, _distribute_delta_amount_smoothly can receive empty
        target_factors when Brazilian fiscal taxes interact with
        deductible_taxes, causing an IndexError.
        """
        if not target_factors:
            return []
        return super()._distribute_delta_amount_smoothly(
            precision_digits, delta_amount, target_factors
        )
