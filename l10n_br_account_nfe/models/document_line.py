# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import models


class DocumentLineNfe(models.Model):
    _inherit = "l10n_br_fiscal.document.line"

    def _nfe_convert_to_company_currency(self, rate):
        """Convert a line in memory, see ``_nfe_in_company_currency``."""
        self.ensure_one()
        origin = self._origin
        currency = self.document_id.currency_id
        mixin_fields = self.env["l10n_br_fiscal.document.line.mixin"]._fields

        # What the engine gives before the conversion tells the taxes changed by
        # the user from the ones it computed.
        tax_fields = [
            name
            for name, field in mixin_fields.items()
            if field.compute == "_compute_tax_fields"
        ]
        self._compute_tax_fields()
        changed = [
            name
            for name in tax_fields
            if self._nfe_is_different(name, origin, currency)
        ]

        values = {
            name: currency.round(origin[name] * rate)
            for name, field in mixin_fields.items()
            if field.type == "monetary"
            and field.store
            and not field.compute
            and origin[name]
        }
        for name, value in values.items():
            self[name] = value

        # The price keeps all its decimals, so that quantity x price gives the
        # total of the item converted once, the same amount of the journal entry.
        if origin.quantity:
            price_unit = currency.round(origin.price_gross * rate) / origin.quantity
        else:
            price_unit = origin.price_unit * rate
        self._nfe_set_exact_price("price_unit", price_unit)
        # computed from the price, but rounded
        fiscal_price = self.fiscal_price
        if fiscal_price:
            self._nfe_set_exact_price(
                "fiscal_price", price_unit / (self.product_id.uot_factor or 1.0)
            )

        if changed:
            # run the pending computation of the taxes, or it would come later and
            # overwrite the amounts of the user
            self.mapped(changed[0])
        for name in changed:
            value = origin[name]
            if mixin_fields[name].type == "monetary":
                value = currency.round(value * rate)
            self[name] = value

    def _nfe_set_exact_price(self, name, value):
        """Set a price in memory without the rounding of the "Product Price"
        precision, which the NF-e does not have (it takes up to 10 decimals)."""
        self.env.cache.set(self, self._fields[name], value)
        self.modified([name])

    def _nfe_is_different(self, name, origin, currency):
        if self._fields[name].type == "monetary":
            return bool(currency.compare_amounts(self[name], origin[name]))
        if self._fields[name].type == "many2one":
            return self[name]._origin != origin[name]
        return self[name] != origin[name]
