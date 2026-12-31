# Copyright (C) 2009  Renato Lima - Akretion, Gabriel C. Stabel
# Copyright (C) 2012  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import api, fields, models


class PurchaseOrderLine(models.Model):
    _name = "purchase.order.line"
    _inherit = [_name, "l10n_br_fiscal.document.line.mixin"]

    @api.model
    def _default_fiscal_operation(self):
        return self.env.company.purchase_fiscal_operation_id

    @api.model
    def _fiscal_operation_domain(self):
        domain = [
            ("state", "=", "approved"),
            ("fiscal_type", "in", ("purchase", "other", "purchase_refund")),
        ]
        return domain

    # Adapt Mixin's fields
    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        default=_default_fiscal_operation,
        domain=lambda self: self._fiscal_operation_domain(),
    )

    # This redundancy is necessary for the system to be able to load the report
    fiscal_operation_line_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation.line",
        string="Operation Line",
        domain="[('fiscal_operation_id', '=', fiscal_operation_id), "
        "('state', '=', 'approved')]",
    )

    quantity = fields.Float(
        string="Mixin Quantity",
        related="product_qty",
    )

    uom_id = fields.Many2one(
        string="Mixin UOM",
        related="product_uom",
    )

    tax_framework = fields.Selection(
        related="order_id.company_id.tax_framework",
        string="Tax Framework",
    )

    comment_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.comment",
        relation="purchase_order_line_comment_rel",
        column1="purchase_line_id",
        column2="comment_id",
        string="Comments",
    )

    # Usado para tornar Somente Leitura os campos totais dos custos
    # de entrega quando a definição for por Linha
    delivery_costs = fields.Selection(
        related="company_id.delivery_costs",
    )

    # adapted for _compute_find_final:
    def _get_document(self):
        self.ensure_one()
        return self.order_id

    @api.depends("product_id", "fiscal_operation_id")
    def _compute_price_unit_fiscal(self):
        # The core purchase module already computes price_unit from seller
        # info (or standard_price fallback) in
        # _compute_price_unit_and_date_planned_and_name. The fiscal mixin's
        # default implementation would blindly overwrite price_unit with
        # standard_price, discarding any value set by the seller pricelist
        # or manually by the user. In purchase, price_unit is entered by the
        # buyer and the fiscal mixin must NOT override it.
        pass

    @api.depends(
        "product_uom_qty",
        "price_unit",
        "fiscal_price",
        "fiscal_quantity",
        "discount_value",
        "freight_value",
        "insurance_value",
        "other_value",
        "taxes_id",
        "fiscal_amount_untaxed",
        "fiscal_amount_tax",
        "fiscal_amount_total",
    )
    def _compute_amount(self):
        """Compute the amounts of the PO line."""
        result = super()._compute_amount()
        for line in self:
            if line.fiscal_operation_id:
                line.update(
                    {
                        "price_subtotal": line.fiscal_amount_untaxed,
                        "price_tax": line.fiscal_amount_tax,
                        "price_total": line.fiscal_amount_total,
                    }
                )
        return result

    def _compute_tax_id(self):
        for line in self:
            res = super()._compute_tax_id()
            if line.fiscal_operation_line_id:
                line.taxes_id = line.fiscal_tax_ids.account_taxes(
                    user_type="purchase",
                    fiscal_operation=line.fiscal_operation_id,
                    company=line.company_id,
                )
            return res

    @api.onchange("fiscal_tax_ids")
    def _onchange_fiscal_tax_ids(self):
        if self.fiscal_operation_line_id:
            self.taxes_id = self.fiscal_tax_ids.account_taxes(
                user_type="purchase",
                fiscal_operation=self.fiscal_operation_id,
                company=self.company_id,
            )

    def _prepare_account_move_line(self, move=False):
        values = super()._prepare_account_move_line(move)
        if values.get("purchase_line_id"):
            line = self.env["purchase.order.line"].browse(
                values.get("purchase_line_id")
            )
            if line.fiscal_operation_id:
                # O caso Brasil se caracteriza por ter a Operação Fiscal
                fiscal_values = line._prepare_br_fiscal_dict()
                # fiscal_quantity must not be copied from PO line because
                # the invoice quantity may differ (e.g. partial receipt).
                # Let _compute_fiscal_quantity recompute it from the
                # invoice line quantity, same approach as l10n_br_sale.
                fiscal_values.pop("fiscal_quantity", None)
                invoice_qty = values.get("quantity")
                if invoice_qty is not None and invoice_qty != fiscal_values.get(
                    "quantity"
                ):
                    # The tax values of the order line are the ones of the
                    # ordered quantity: recompute them for the billed one, as
                    # l10n_br_sale does for the invoiced quantity.
                    virtual = self.env["l10n_br_fiscal.document.line"].new(
                        fiscal_values
                    )
                    virtual.quantity = invoice_qty
                    fiscal_values = {
                        fname: virtual._fields[fname].convert_to_write(
                            virtual[fname], virtual
                        )
                        for fname in fiscal_values
                    }
                fiscal_values.update(values)
                values.update(fiscal_values)

        return values

    def _get_fiscal_partner(self):
        self.ensure_one()
        partner = super()._get_fiscal_partner()
        if partner.id != partner.address_get(["invoice"]).get("invoice"):
            partner = self.env["res.partner"].browse(
                partner.address_get(["invoice"]).get("invoice")
            )
        return partner

    def _setup_complete(self):
        # /!\ LOW-LEVEL OVERRIDE (registry setup) /!\
        # The BR fiscal mixin uses many fields with precompute=True,
        # but purchase does not have all dependencies ready at create time.
        # Since we have hundreds of fields, instead of overriding each one,
        # we set precompute=False dynamically here.
        res = super()._setup_complete()
        mixin = self.env["l10n_br_fiscal.document.line.mixin"]
        mixin_fields = mixin._fields
        for name, field in self._fields.items():
            mixin_field = mixin_fields.get(name)
            if not mixin_field:
                continue
            if mixin_field.compute in (
                "_compute_price_unit_fiscal",
                "_compute_product_fiscal_fields",
                "_compute_fiscal_quantity",
                "_compute_fiscal_price",
                "_compute_fiscal_tax_ids",
                "_compute_tax_classification_id",
                "_compute_tax_fields",
                "_compute_fiscal_operation_line_id",
                "_compute_comment_ids",
            ) and getattr(mixin_field, "precompute", False):
                field.precompute = False
        return res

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
