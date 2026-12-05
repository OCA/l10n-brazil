# @ 2019 Akretion - www.akretion.com.br -
#   Magno Costa <magno.costa@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import Command, api, fields, models


class SaleOrderLine(models.Model):
    _name = "sale.order.line"
    _inherit = [_name, "l10n_br_fiscal.document.line.mixin"]

    @api.model
    def _fiscal_operation_domain(self):
        domain = [
            ("fiscal_operation_type", "=", "out"),
            ("state", "=", "approved"),
            ("fiscal_type", "not ilike", "%refund%"),
        ]
        return domain

    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        domain=lambda self: self._fiscal_operation_domain(),
    )

    # This redundancy is necessary for the system to be able to load the report
    fiscal_operation_line_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation.line",
        string="Operation Line",
        domain="[('fiscal_operation_id', '=', fiscal_operation_id), "
        "('state', '=', 'approved')]",
    )

    # Adapt Mixin's fields
    fiscal_tax_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.tax",
        relation="fiscal_sale_line_tax_rel",
        column1="document_id",
        column2="fiscal_tax_id",
        string="Fiscal Taxes",
    )

    quantity = fields.Float(
        string="Product Uom Quantity",
        related="product_uom_qty",
    )

    fiscal_qty_delivered = fields.Float(
        string="Fiscal Utm Qty Delivered",
        compute="_compute_qty_delivered",
        compute_sudo=True,
        store=True,
        digits="Product Unit of Measure",
    )

    uom_id = fields.Many2one(
        related="product_uom",
    )

    tax_framework = fields.Selection(
        related="order_id.company_id.tax_framework",
        string="Tax Framework",
    )

    partner_id = fields.Many2one(
        comodel_name="res.partner",
        related="order_id.partner_id",
        string="Partner",
    )

    # Add Fields in model sale.order.line
    price_gross = fields.Monetary(
        compute="_compute_amount",
        string="Gross Amount",
        store=True,
        precompute=True,
    )

    comment_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.comment",
        relation="sale_order_line_comment_rel",
        column1="sale_line_id",
        column2="comment_id",
        string="Comments",
    )

    discount_fixed = fields.Boolean(string="Fixed Discount?")

    discount = fields.Float(
        compute="_compute_discounts",
        inverse="_inverse_discount",
        store=True,
        precompute=True,
    )

    discount_value = fields.Monetary(
        compute="_compute_discounts",
        inverse="_inverse_discount_value",
        store=True,
        precompute=True,
    )

    # Usado para tornar Somente Leitura os campos dos custos
    # de entrega quando a definição for por Total
    delivery_costs = fields.Selection(
        related="company_id.delivery_costs",
    )
    force_compute_delivery_costs_by_total = fields.Boolean(
        related="order_id.force_compute_delivery_costs_by_total"
    )

    # Fields compute need parameter compute_sudo
    price_subtotal = fields.Monetary(compute_sudo=True)
    # Redefining the field as Monetary drops the compute of the Float field of
    # the sale module: without it, the taxes are only stored as a side effect
    # of the computation of price_subtotal
    price_tax = fields.Monetary(
        compute="_compute_amount", store=True, precompute=True, compute_sudo=True
    )

    user_total_discount = fields.Boolean(compute="_compute_user_total_discount")
    user_discount_value = fields.Boolean(compute="_compute_user_discount_value")

    cnae_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.cnae",
        string="CNAE Code",
        domain=lambda self: self._cnae_domain(),
    )

    # adapted for _compute_find_final:
    def _get_document(self):
        self.ensure_one()
        return self.order_id

    # Depends on price_unit because we need a field to force compute in new records
    # not created yet. This field is necessary to compute readonly condition for
    # discount/discount value.
    @api.depends("price_unit")
    def _compute_user_total_discount(self):
        for rec in self:
            if self.env.user.has_group("l10n_br_sale.group_total_discount"):
                rec.user_total_discount = True
            else:
                rec.user_total_discount = False

    # Depends on price_unit because we need a field to force compute in new records
    # not created yet. This field is necessary to compute readonly condition for
    # discount/discount value.
    @api.depends("price_unit")
    def _compute_user_discount_value(self):
        for rec in self:
            if self.env.user.has_group("l10n_br_sale.group_discount_per_value"):
                rec.user_discount_value = True
            else:
                rec.user_discount_value = False

    @api.model
    def _cnae_domain(self):
        company = self.env.company
        domain = []
        if company.cnae_main_id and company.cnae_secondary_ids:
            cnae_main_id = (company.cnae_main_id.id,)
            cnae_secondary_ids = company.cnae_secondary_ids.ids
            domain = ["|", ("id", "in", cnae_secondary_ids), ("id", "=", cnae_main_id)]
        return domain

    def _get_protected_fields(self):
        protected_fields = super()._get_protected_fields()
        return protected_fields + [
            "fiscal_tax_ids",
            "fiscal_operation_id",
            "fiscal_operation_line_id",
        ]

    @api.depends(
        "product_uom_qty",
        "price_unit",
        "discount",
        "fiscal_price",
        "fiscal_quantity",
        "discount_value",
        "freight_value",
        "insurance_value",
        "other_value",
        "tax_id",
        # The fiscal amounts are computed from the tax values, which are not
        # ready yet when the line is created on the server (e.g. by a wizard)
        "fiscal_amount_untaxed",
        "fiscal_amount_tax",
        "fiscal_amount_total",
    )
    def _compute_amount(self):
        """Compute the amounts of the SO line."""
        result = super()._compute_amount()
        for line in self:
            # price_gross is computed by this method too: assign it, otherwise
            # it is reset and the order totals are computed with a gross of 0
            line.price_gross = (line.currency_id or self.env.ref("base.BRL")).round(
                line.price_unit * line.quantity
            )
            if line.fiscal_operation_id:
                line.update(
                    {
                        "price_subtotal": line.fiscal_amount_untaxed,
                        "price_tax": line.fiscal_amount_tax,
                        "price_total": line.fiscal_amount_total,
                    }
                )
        return result

    @api.model_create_multi
    def create(self, vals_list):
        # A down payment is not a sale of goods or services: it never carries
        # a fiscal operation nor taxes on a Brazilian order.
        for vals in vals_list:
            if not vals.get("is_downpayment") or not vals.get("order_id"):
                continue
            order = self.env["sale.order"].browse(vals["order_id"])
            if order.fiscal_operation_id:
                vals["fiscal_operation_id"] = False
                vals["fiscal_operation_line_id"] = False
                vals["tax_id"] = [Command.clear()]
        return super().create(vals_list)

    @api.depends("invoice_lines.balance", "invoice_lines.cfop_id")
    def _compute_qty_invoiced(self):
        # A down payment line counts as invoiced from the balance of its invoice
        # lines, which a capped deduction changes without changing the quantity
        # (see account.move#_cap_financial_only_deductions).
        res = super()._compute_qty_invoiced()
        # The simple billing of a sale for future delivery is not the invoice
        # of the goods: they are invoiced by the delivery that follows it.
        for line in self:
            line.qty_invoiced -= line._get_simple_billing_qty()
        return res

    def _get_simple_billing_qty(self):
        """Quantity of the line in simple billings of a sale for future
        delivery (CFOP x.922)."""
        self.ensure_one()
        qty = 0.0
        for inv_line in self._get_invoice_lines():
            move = inv_line.move_id
            if not inv_line.cfop_id or not inv_line.cfop_id._is_simple_billing():
                continue
            if move.state == "cancel" and move.payment_state != "invoicing_legacy":
                continue
            sign = {"out_invoice": 1, "out_refund": -1}.get(move.move_type, 0)
            qty += sign * inv_line.product_uom_id._compute_quantity(
                inv_line.quantity, self.product_uom, round=False
            )
        return qty

    def _is_br_downpayment(self):
        self.ensure_one()
        return self.is_downpayment and bool(self.order_id.fiscal_operation_id)

    def _deduct_downpayment_remaining_amount(self):
        """The final invoice deducts what is left of the down payment. Flows
        that deduct a share of it on each invoice (invoice plans) turn it off."""
        self.ensure_one()
        return True

    def _get_downpayment_remaining_amount(self):
        """Amount of the down payment invoiced and not deducted yet from the
        final invoices, in the currency of the order."""
        self.ensure_one()
        order = self.order_id
        amount = 0.0
        for inv_line in self._get_invoice_lines():
            move = inv_line.move_id
            if move.state == "cancel":
                continue
            if move.move_type == "out_invoice":
                sign = 1
            elif move.move_type == "out_refund":
                sign = -1
            else:
                continue
            amount += sign * inv_line.currency_id._convert(
                inv_line.price_subtotal,
                order.currency_id,
                order.company_id,
                move.invoice_date or move.date or fields.Date.context_today(self),
                round=False,
            )
        return order.currency_id.round(amount)

    def _prepare_invoice_line(self, **optional_values):
        self.ensure_one()
        if self._is_br_downpayment():
            res = super()._prepare_invoice_line(**optional_values)
            res["tax_ids"] = [Command.clear()]
            if (
                res.get("quantity", 0.0) < 0
                and self._deduct_downpayment_remaining_amount()
            ):
                # One deduction line with the amount still to deduct: a final
                # invoice may have deducted only part of it (see
                # account.move#_cap_financial_only_deductions).
                res["quantity"] = -1.0
                res["price_unit"] = self._get_downpayment_remaining_amount()
            return res
        result = {}
        super_result = super()._prepare_invoice_line(**optional_values)
        # operation of a simple billing (see sale.order#_create_simple_billing)
        operation = self.env.context.get("l10n_br_simple_billing_operation")
        account_taxes = False
        if not self.display_type and self.fiscal_operation_id:
            result = self._prepare_br_fiscal_dict()
            invoice_qty = super_result["quantity"]
            if operation:
                fiscal_values = self._prepare_operation_fiscal_values(operation)
                account_taxes = (
                    self.env["l10n_br_fiscal.tax"]
                    .browse(fiscal_values["fiscal_tax_ids"][0][2])
                    .account_taxes(
                        user_type="sale",
                        fiscal_operation=operation,
                        company=self.company_id,
                    )
                )
                result.update(fiscal_values)
            if operation or invoice_qty != result["quantity"]:
                # Tax fields must be recomputed for the invoiced quantity.
                virtual = self.env["l10n_br_fiscal.document.line"].new(result)
                virtual.quantity = invoice_qty
                if operation:
                    virtual._compute_tax_fields()
                result = {
                    fname: virtual._fields[fname].convert_to_write(
                        virtual[fname], virtual
                    )
                    for fname in result
                }
        result.update(super_result)
        if account_taxes is not False:
            result["tax_ids"] = [Command.set(account_taxes.ids)]
        return result

    @api.depends(
        "qty_delivered_method",
        "analytic_line_ids.so_line",
        "analytic_line_ids.unit_amount",
        "analytic_line_ids.product_uom_id",
    )
    def _compute_qty_delivered(self):
        result = super()._compute_qty_delivered()
        for line in self:
            line.fiscal_qty_delivered = 0.0
            if line.product_id.invoice_policy == "delivery":
                if line.uom_id == line.uot_id:
                    line.fiscal_qty_delivered = line.qty_delivered

            if line.uom_id != line.uot_id:
                line.fiscal_qty_delivered = (
                    line.qty_delivered * line.product_id.uot_factor
                )
        return result

    def need_change_discount_value(self):
        return not self.user_discount_value or (
            self.user_total_discount and not self.discount_fixed
        )

    @api.depends(
        "order_id",
        "order_id.discount_rate",
        "discount_fixed",
        "product_uom_qty",
        "price_unit",
        "discount",
        "discount_value",
    )
    def _compute_discounts(self):
        for line in self:
            if not line.discount_fixed and line.user_total_discount:
                line.discount = line.order_id.discount_rate
            elif not line.need_change_discount_value():
                line.discount = (line.discount_value * 100) / (
                    line.product_uom_qty * line.price_unit or 1
                )
            if line.need_change_discount_value():
                line.discount_value = (line.product_uom_qty * line.price_unit) * (
                    line.discount / 100
                )

    def _inverse_discount(self):
        for line in self:
            line.discount_value = (line.product_uom_qty * line.price_unit) * (
                line.discount / 100
            )

    def _inverse_discount_value(self):
        for line in self:
            line.discount = (line.discount_value * 100) / (
                line.product_uom_qty * line.price_unit or 1
            )

    def _compute_price_unit_fiscal(self):
        for line in self:
            if (
                line.product_id
                and line.fiscal_operation_id.default_price_unit == "sale_price"
                and line.order_id.pricelist_id
                and line.order_id.partner_id
            ):
                price = line.with_company(line.company_id)._get_display_price()
                line.price_unit = line.product_id._get_tax_included_unit_price(
                    line.company_id,
                    line.order_id.currency_id,
                    line.order_id.date_order,
                    "sale",
                    fiscal_position=line.order_id.fiscal_position_id,
                    product_price_unit=price,
                    product_currency=line.currency_id,
                )
            elif line.fiscal_operation_id.default_price_unit == "cost_price":
                line.price_unit = line.product_id.standard_price
            else:
                line.price_unit = 0

    def _get_fiscal_partner(self):
        """
        Return partner_invoice_id if different from partner.
        partner_invoice_id is auto filled when the partner
        has some invoicing contact defined, but it can be changed.
        """
        self.ensure_one()
        partner = super()._get_fiscal_partner()
        if partner != self.order_id.partner_invoice_id:
            partner = self.order_id.partner_invoice_id

        return partner

    @api.depends(
        "product_id",
        "company_id",
        "fiscal_tax_ids",
        "fiscal_operation_id",
        "fiscal_operation_line_id",
    )
    def _compute_tax_id(self):
        """Compute taxes based on fiscal operation or fallback to default behavior."""
        lines_with_fiscal_operation = self.filtered(
            lambda line: line.fiscal_operation_line_id
        )
        lines_without_fiscal_operation = self - lines_with_fiscal_operation

        for line in lines_with_fiscal_operation:
            line.tax_id = line.fiscal_tax_ids.account_taxes(
                user_type="sale",
                fiscal_operation=line.fiscal_operation_id,
                company=line.company_id,
            )

        if lines_without_fiscal_operation:
            return super(
                SaleOrderLine, lines_without_fiscal_operation
            )._compute_tax_id()

    @api.model
    def _get_total_for_tax_totals(self):
        # Not order_id.amount_total: the tax totals are also computed inside
        # the computation of the order amounts, where reading that field gives
        # back its old value (0 on a new order) and it ends up as the amount
        # of the order, for ever. Orders without fiscal operation have nothing
        # to adjust: their total is the standard one.
        order = self.order_id
        if not order.fiscal_operation_id:
            return None
        return sum(order.order_line.mapped("fiscal_amount_total"))
