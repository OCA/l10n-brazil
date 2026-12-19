See my detailed OCA Days explanations here:
<https://www.youtube.com/watch?v=6gFOe7Wh8uA>

You are also encouraged to look at the tests directory which features a
full blown example from the famous PurchaseOrder.xsd from Microsoft
tutorials.

## Automatic spec views

A concrete spec model can inherit `spec.ViewMixin` (also exposed as
`spec_view.SpecViewMixin`) to get its form generated from the schema tree:

- a model with no hand written form gets a form built from the leiaute;
- a model that already has a form gets a page (or a group) injected with the
  spec fields the view does not show yet, using the
  `_<prefix>_view_only_missing_fields` attribute;
- `_<prefix>_view_field_settings` tunes a field or a group (label, widget,
  modifiers), `_<prefix>_view_skip_fields` drops fields;
- `_<prefix>_view_field_groups` maps a spec path to a `res.groups` xmlid: the
  generated nodes carry a `groups` attribute, so an occasional leiaute group
  is only shown to the users of the matching group;
- `_<prefix>_view_target_views` restricts the generated page to some form
  views (xmlids): when a module defines one primary form per document type,
  the extras page is injected into that type form only and the generic form
  stays untouched.

The generated nodes are injected on the combined arch before Odoo
post-processes the view, so the field map and the group and access rules are
resolved by Odoo itself. Only form views are generated or enriched; list
views are left as written (a generated page on a one2many model is a form
popup feature, not a list column source).

A model stacking several schemas (the fiscal document stacks NF-e, CT-e, MDF-e
and NFS-e) gets one generated page per schema: each module declares its own
``_<prefix>_view_*`` hooks and ``_<prefix>_view_invisible`` keeps its page
hidden on the other document types. ``_<prefix>_view_readonly`` generates a
read-only audit page for values prepared at export time. Fields overridden as
``related`` on the concrete model are skipped from the generated pages (they
alias another field), and non-stored computed fields are skipped too (they may
only compute for their own document type); stored computed fields keep their
Odoo read-only state.
