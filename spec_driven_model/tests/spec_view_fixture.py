# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).
"""Fake schema models for the SpecViewMixin tests.

Kept out of test_spec_model's poxsd schema so the concrete models built from
it do not alter the mappings the other suites rely on.
"""
from odoo import fields, models

from odoo.addons.spec_driven_model.models import spec_models, spec_view


class SpecViewMixin(models.AbstractModel):
    _description = "Abstract Model"
    _name = "spec.mixin.specview"


class Root(models.AbstractModel):
    _description = "SpecView root"
    _name = "specview.10.root"
    _inherit = "spec.mixin.specview"
    _binding_type = "Root"

    specview10_name = fields.Char(xsd_required=True)

    specview10_note = fields.Char()

    specview10_child = fields.Many2one(
        comodel_name="specview.10.child",
        xsd_required=True,
    )

    specview10_gated = fields.Many2one(
        comodel_name="specview.10.gated",
    )


class Child(models.AbstractModel):
    _description = "SpecView child"
    _name = "specview.10.child"
    _inherit = "spec.mixin.specview"
    _binding_type = "Child"

    specview10_code = fields.Char(xsd_required=True)

    specview10_extra = fields.Char()


class Gated(models.AbstractModel):
    _description = "SpecView gated group"
    _name = "specview.10.gated"
    _inherit = "spec.mixin.specview"
    _binding_type = "Gated"

    specview10_secret = fields.Char()

    specview10_level = fields.Integer()


class SpecViewDoc(spec_models.StackedModel, spec_view.SpecViewMixin):
    _name = "specview.10.doc"
    _description = "SpecView Test Document"
    _inherit = ["specview.10.root"]

    _spec_schema = "specview"
    _spec_version = "10"

    _specview10_odoo_module = (
        "odoo.addons.spec_driven_model.tests.spec_view_fixture"
    )
    _specview10_stacking_mixin = "specview.10.root"
    _specview10_stacking_force_paths = ("root.gated",)

    _specview10_view_field_groups = {
        "root.gated": "spec_driven_model.group_specview_gated",
    }
    _specview10_view_only_missing_fields = True

    _specview10_view_field_settings = {
        "specview10_note": {"placeholder": "Type a note"},
    }

    def _spec_prefix(self, split=False):
        if self._context.get("spec_schema"):
            return super()._spec_prefix(split=split)
        return ("specview", "10") if split else "specview10"

    def _get_spec_view_page_title(self, spec_prefix):
        if spec_prefix == "specview10":
            return "SpecView Extra Fields"
        return super()._get_spec_view_page_title(spec_prefix)
