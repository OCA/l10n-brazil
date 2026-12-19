# Copyright (C) 2025 - TODAY Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import logging

from odoo import api, models
from odoo.tools import mute_logger

_logger = logging.getLogger(__name__)


class InheritsCheckMuteLogger(mute_logger):
    """
    Mute the Model#_inherits_check warning
    because the _inherits field is not required.
    (some account.move may have no fiscal document)
    """

    def filter(self, record):
        msg = record.getMessage()
        if "Field definition for _inherits reference" in msg:
            return 0
        return super().filter(record)


class FiscalDecoratorMixin(models.AbstractModel):
    _name = "l10n_br_account.decorator.mixin"
    _description = """A mixin to decorate l10n_br_fiscal_document(.line) easily.
    It specially deals with related and compute fields inherited with _inherits.
    """
    _fiscal_decorator_model = None

    @api.model
    def _inherits_check(self):
        """
        Overriden to avoid the super method to set the fiscal_document(_line)_id
        field as required.
        """
        with InheritsCheckMuteLogger("odoo.models"):  # mute spurious warnings
            res = super()._inherits_check()
        if self._fiscal_decorator_model is not None:
            field_name = self._inherits[self._fiscal_decorator_model]
            field = self._fields.get(field_name)
            field.required = False  # unset the required = True assignement
        return res

    def _new_fiscal_decorated_record(self):
        """New (in memory) fiscal record of a record in a form that has none.

        The ORM gives a new parent to a record that is not saved yet, with the
        values of its inherited fields (see Many2one.__get__). A saved record
        without fiscal record (an invoice saved without document type) does
        not get one, and then nothing fiscal can be computed in the form. This
        does the same as the ORM for it; the save creates the real record.
        """
        self.ensure_one()
        delegate_fname = self._inherits[self._fiscal_decorator_model]
        values = {
            fname: value
            for fname, value in self._cache.items()
            if self._fields[fname].inherited
            and self._fields[fname].related.split(".")[0] == delegate_fname
        }
        return self.env[self._fiscal_decorator_model].new(values)

    @api.model_create_multi
    def create(self, vals_list):
        return super(
            FiscalDecoratorMixin,
            self.with_context(create_from_account=True, allow_fiscal_access=True),
        ).create(vals_list)
