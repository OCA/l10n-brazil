# Copyright 2019-TODAY Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).
# ruff: noqa: E501, C901
import logging

from lxml import etree
from lxml.builder import E

from odoo import api, models

_logger = logging.getLogger(__name__)


def get_concrete_model_name(env, abstract_model_name):
    from .spec_models import SPEC_MIXIN_MAPPINGS  # Local import for safety

    if not abstract_model_name:  # Should not happen if field def is correct
        return None
    return SPEC_MIXIN_MAPPINGS[env.cr.dbname].get(
        abstract_model_name, abstract_model_name
    )


class SpecViewMixin(models.AbstractModel):
    _name = "spec.mixin.view"
    # no _description here: when mixed in through Python inheritance a
    # _description attribute on the mixin shadows the description of the
    # concrete model it is merged into

    # --- Configuration Hooks (to be overridden by concrete models) ---

    def _get_spec_view_page_title(self, spec_prefix):
        """Return the title for the spec tab/page/group."""
        title = getattr(self, f"_{spec_prefix}_view_page_title", None)
        if title:
            return title
        return f"{spec_prefix.upper()} Details"

    def _get_spec_view_invisible(self, spec_prefix):
        """Domain expression hiding the generated page/group when not relevant."""
        return getattr(self, f"_{spec_prefix}_view_invisible", None)

    def _is_spec_view_readonly(self, spec_prefix):
        """Generate the whole fragment read-only (e.g. export-prepared values)."""
        return bool(getattr(self, f"_{spec_prefix}_view_readonly", False))

    @api.model
    def _get_spec_view_prefixes(self):
        """Return every spec schema stacked on this model that opted in.

        A model such as l10n_br_fiscal.document stacks several schemas (NF-e,
        CT-e, MDF-e, NFS-e) from different modules: each one registers its own
        ``_<prefix>_view_*`` hooks and must get its own generated page.
        ``spec_prefix`` in the context still forces a single schema.
        """
        context_prefix = self._context.get("spec_prefix")
        if context_prefix:
            return [context_prefix]
        prefixes = []
        view_hooks = (
            "only_missing_fields",
            "field_settings",
            "field_groups",
            "page_title",
            "skip_fields",
            "invisible",
            "readonly",
            "target_views",
        )
        for klass in type(self).mro():
            for attr in klass.__dict__:
                if not attr.endswith("_stacking_mixin"):
                    continue
                prefix = attr[1 : -len("_stacking_mixin")]
                if not prefix or prefix in prefixes:
                    continue
                if not getattr(self, f"_{prefix}_odoo_module", None):
                    continue
                if not any(
                    hasattr(self, f"_{prefix}_view_{hook}") for hook in view_hooks
                ):
                    continue
                prefixes.append(prefix)
        if prefixes:
            return prefixes
        fallback = self._spec_prefix() if hasattr(self, "_spec_prefix") else None
        return [fallback] if fallback else []

    def _get_spec_view_field_settings(self, spec_prefix):
        """
        Return a dictionary for field-specific view customizations.
        Example:
        {
            'my_prefix_field_name': {'widget': 'many2many_tags', 'attrs': "{'invisible': [('state', '=', 'done')]}"},
            'my_prefix_other_field': {'invisible': "1"} # Static invisibility
        }
        """
        return getattr(self, f"_{spec_prefix}_view_field_settings", {})

    def _get_spec_view_skip_fields(self, spec_prefix):
        """Fields that must never reach the generated view.

        ``brl_currency_id`` is the currency helper every spec mixin declares for
        its Monetary fields: it is not part of the leiaute and showing it only
        adds noise. Override to skip more (a computed technical field, for
        instance).
        """
        return {"brl_currency_id"} | set(
            getattr(self, f"_{spec_prefix}_view_skip_fields", ())
        )

    def _get_spec_view_custom_xml_override(self, spec_prefix, path_str):
        """
        Return custom XML (string) to replace auto-generated
        part for a given path_str (e.g., 'parent_group.child_group' or 'parent.field_representing_group').
        Return None to use auto-generation.
        """
        # _logger.debug(f"SPEC_VIEW_OVERRIDE_CHECK: Model {self._name}, Prefix {spec_prefix}, Path {path_str}")
        return None  # Default: no override

    def _get_spec_view_field_groups(self, spec_prefix):
        """Optional leiaute groups shown only to a user group.

        ``{path: "module.group_xmlid"}`` where the path is relative to the spec
        root (``det.prod.comb`` for the NF-e fuel group, for instance). The
        generated nodes carry a ``groups`` attribute, so Odoo shows them to the
        group members only without cluttering every document form.
        """
        return getattr(self, f"_{spec_prefix}_view_field_groups", {})

    def _get_spec_view_target_views(self, spec_prefix):
        """Form views (xmlids) the generated fragment is restricted to.

        ``None`` means every form view of the model receives the fragment.
        When an electronic document module defines one primary form view per
        document type (e.g. NF-e, CT-e...), it lists its primary view here so
        the generated page is injected only into that type form and the
        generic fiscal document form stays untouched.
        """
        return getattr(self, f"_{spec_prefix}_view_target_views", None)

    @api.model
    def _spec_view_view_matches_target(self, view, spec_prefix):
        target_xmlids = self._get_spec_view_target_views(spec_prefix)
        if not target_xmlids:
            return True
        if not view:
            return False
        target_ids = set()
        for xmlid in target_xmlids:
            target = self.env.ref(xmlid, raise_if_not_found=False)
            if target:
                target_ids.add(target.id)
        current = view
        while current:
            if current.id in target_ids:
                return True
            current = current.inherit_id
        return False

    def _get_spec_view_only_missing_fields(self, spec_prefix):
        """Generate only the spec fields not already shown by the view.

        Meant for the fragment injected into an existing business form: the
        tabs already displaying a field are the reference, the generated page
        carries the rest of the leiaute.
        """
        return getattr(self, f"_{spec_prefix}_view_only_missing_fields", False)

    @api.model
    def _spec_view_path_group(self, spec_prefix, path):
        """Group xmlid gating a spec path, None when the path is ungated.

        The deepest declared gate wins (``det.prod.comb`` over ``det.prod``).
        """
        field_groups = self._get_spec_view_field_groups(spec_prefix)
        if not field_groups:
            return None
        for gate_path in sorted(field_groups, key=len, reverse=True):
            if path == gate_path or path.startswith(f"{gate_path}."):
                return field_groups[gate_path]
        return None

    # --- Main View Generation Logic ---

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        """Inject the generated spec fragment into the combined form arch.

        Working at the ``_get_view`` level (before Odoo post-processes the
        view) lets Odoo itself build the field map of the generated fields and
        of their inline subviews, evaluate the modifiers and resolve the
        ``groups`` attributes per user.

        Only form views are generated or enriched: list, kanban and other
        views are returned untouched (e.g. the document line list view keeps
        its hand written columns, the extras page is a form popup feature).
        """
        arch, view = super()._get_view(view_id, view_type, **options)

        if self._context.get("spec_view_processed") or view_type != "form":
            return arch, view

        prefixes = self._get_spec_view_prefixes()
        if not prefixes:
            return arch, view

        # Views created by _create_default_spec_views already CONTAIN the spec
        # content: injecting it again would duplicate every field.
        if view and ".spec.auto" in (view.name or ""):
            return arch, view

        doc = arch

        for current_spec_prefix in prefixes:
            if not self._spec_view_view_matches_target(view, current_spec_prefix):
                continue
            schema_part = current_spec_prefix.rstrip("0123456789")
            is_stacked = bool(
                getattr(self, f"_{current_spec_prefix}_stacking_mixin", None)
            )
            has_spec_mixin_in_inherit = any(
                isinstance(base_name, str) and base_name.startswith(f"{schema_part}.")
                for base_name in getattr(self, "_inherit", [])
            )
            is_direct_spec_model = self._name.startswith(f"{schema_part}.")

            if (
                not is_stacked
                and not has_spec_mixin_in_inherit
                and not is_direct_spec_model
            ):
                continue

            injection_point = None
            injection_mode = "page"

            if doc.xpath("//notebook"):
                injection_point = doc.xpath("//notebook")[0]
                injection_mode = "page"
            elif doc.xpath("//sheet"):
                injection_point = doc.xpath("//sheet")[0]
                # A model with no stored form view is rendered with Odoo's
                # auto-generated default form: the generated spec form IS the
                # form, so replace the sheet content instead of appending below
                # it.
                if not view and (is_direct_spec_model or is_stacked):
                    injection_mode = "replace_sheet_content"
                else:
                    injection_mode = "group"
            elif doc.xpath("//form"):
                injection_point = doc.xpath("//form")[0]
                injection_mode = "append_to_form"

            if injection_point is None and is_direct_spec_model:
                doc = E.form()
                doc.set("string", self._description or self._name)
                sheet = E.sheet()
                doc.append(sheet)
                injection_point = sheet
                injection_mode = "replace_sheet_content"

            if injection_point is None:
                continue

            extra_skip_fields = None
            if injection_mode in (
                "page",
                "group",
                "append_to_form",
            ) and self._get_spec_view_only_missing_fields(current_spec_prefix):
                extra_skip_fields = set(doc.xpath("//field/@name"))
            spec_arch_fragment, _new_fields = self._build_spec_view_fragment(
                current_spec_prefix, extra_skip_fields=extra_skip_fields
            )
            if spec_arch_fragment is None or not list(spec_arch_fragment):
                continue

            page_or_group_title = self._get_spec_view_page_title(current_spec_prefix)
            page_invisible = self._get_spec_view_invisible(current_spec_prefix)
            if injection_mode == "page":
                page = E.page(string=page_or_group_title)
                if page_invisible:
                    page.set("invisible", str(page_invisible))
                for child in list(spec_arch_fragment):
                    page.append(child)
                injection_point.append(page)
            elif injection_mode == "group":
                if spec_arch_fragment.tag == "group":
                    spec_arch_fragment.set("string", page_or_group_title)
                    if not spec_arch_fragment.get("col"):
                        spec_arch_fragment.set("col", "4")
                    if not spec_arch_fragment.get("colspan"):
                        spec_arch_fragment.set("colspan", "4")
                    if page_invisible:
                        spec_arch_fragment.set("invisible", str(page_invisible))
                    injection_point.append(spec_arch_fragment)
                else:
                    outer_group = E.group(
                        string=page_or_group_title, col="4", colspan="4"
                    )
                    if page_invisible:
                        outer_group.set("invisible", str(page_invisible))
                    for child in list(spec_arch_fragment):
                        outer_group.append(child)
                    injection_point.append(outer_group)
            elif injection_mode == "replace_sheet_content":
                for child_node in list(injection_point):
                    injection_point.remove(child_node)
                if spec_arch_fragment.tag == "group":
                    spec_arch_fragment.set("col", "4")
                    spec_arch_fragment.set("string", page_or_group_title)
                if not injection_point.get("string"):
                    injection_point.set("string", self._description or self._name)
                injection_point.append(spec_arch_fragment)
            elif injection_mode == "append_to_form":
                for child_node in list(spec_arch_fragment):
                    injection_point.append(child_node)

        balanced = self._balance_form_arch(etree.tostring(doc, encoding="unicode"))
        return etree.fromstring(balanced), view

    # Technical fields a generated child model carries and that make no sense in
    # an inline form: the currency of the monetary widgets, and the back-reference
    # many2one to the record holding the one2many.
    _SPEC_VIEW_TECHNICAL_FIELDS = ("brl_currency_id",)

    # A group only qualifies for the two column re-layout when it holds these.
    _SPEC_VIEW_FLAT_TAGS = ("field", "newline", "separator", "label", "div")

    @api.model
    def _balance_form_arch(self, arch_str):
        """Clean the generated arch and lay its groups out in two columns.

        The recursive builder emits flat ``<group col="4">`` containers with
        ``<newline/>`` breaks. With rows of one to three fields the label column
        collapses and the last field of the row swallows the remaining width,
        which is the "narrow left, huge right" form. Odoo's own forms use
        ``<group><group col="2">...<group col="2">...</group></group>``: every
        column keeps a quarter of the width and each label sits next to its
        field.

        Two generated artefacts are dropped on the way, because an inline view
        is a separate model from the client's point of view and its field map
        only carries the columns the arch asks for.
        """
        doc = etree.fromstring(arch_str)
        for node in list(doc.iter("field")):
            if (node.get("name") or "") in self._SPEC_VIEW_TECHNICAL_FIELDS:
                parent = node.getparent()
                if parent is not None:
                    parent.remove(node)
        for o2m in list(doc.iter("field")):
            o2m_name = o2m.get("name") or ""
            if not o2m_name:
                continue
            inline_list = o2m.find("list")
            if inline_list is not None:
                for cell in list(inline_list):
                    if self._is_back_reference(cell.get("name") or "", o2m_name):
                        inline_list.remove(cell)
            for inline_form in o2m.findall("form"):
                for node in list(inline_form.iter("field")):
                    if self._is_back_reference(node.get("name") or "", o2m_name):
                        parent = node.getparent()
                        if parent is not None:
                            parent.remove(node)
        for group in reversed(list(doc.iter("group"))):
            self._relayout_group(group)
        return etree.tostring(doc, encoding="unicode")

    @staticmethod
    def _is_back_reference(field_name, o2m_name):
        """Is this m2o the pointer back to the record holding the inline form?

        Generated children name it ``<parent model>_<o2m field>_id`` (for
        instance ``purchaseorder_items_line_id``). Leaving it in an
        inline view breaks the web client: the relation is a separate model,
        whose field map only carries what the arch asks for, and the missing
        pointer makes the client fail with "field is undefined" while parsing.
        """
        return (
            bool(o2m_name)
            and field_name.startswith(f"{o2m_name}_")
            and field_name.endswith("_id")
        )

    def _relayout_group(self, group):
        if group is None or not len(group):
            return
        if any(child.tag not in self._SPEC_VIEW_FLAT_TAGS for child in group):
            # Semantic sub-groups, notebooks, hand made layouts: keep them.
            return
        scalars, relational = [], []
        for child in group:
            if child.tag == "newline":
                # The two column layout makes the forced breaks pointless, and
                # they are exactly what left a half empty row behind.
                continue
            if child.tag != "field":
                scalars.append(child)
                continue
            if child.find("list") is not None or child.find("form") is not None:
                relational.append(child)
            else:
                scalars.append(child)
        if len(scalars) < 3 and not relational:
            return
        for child in list(group):
            group.remove(child)
        # The wrapper now holds two column groups: a col count on it would only
        # fight with theirs.
        group.attrib.pop("col", None)
        half = (len(scalars) + 1) // 2
        for chunk in (scalars[:half], scalars[half:]):
            column = E.group(col="2")
            column.extend(chunk)
            if len(column):
                group.append(column)
        for child in relational:
            if child.tag == "field" and not child.get("colspan"):
                child.set("colspan", "2")
            group.append(child)

    def _apply_spec_view_readonly_default(
        self, lxml_node, field_view_config, readonly_default
    ):
        if readonly_default and "readonly" not in field_view_config:
            lxml_node.set("readonly", "1")

    @api.model
    def _flat_form_arch(self, model):
        """Form arch for a model that has no spec view of its own."""
        form = E.form()
        sheet = E.sheet()
        form.append(sheet)
        group = E.group(col="4")
        sheet.append(group)
        for name, field in model._fields.items():
            if (
                name in ("id", "display_name")
                or field.automatic
                or field.type in ("one2many", "many2many", "binary")
                or "_choice" in name
                or name in self._SPEC_VIEW_TECHNICAL_FIELDS
            ):
                continue
            group.append(E.field(name=name))
        return etree.tostring(form, encoding="unicode")

    @api.model
    def _prune_empty_nodes(self, node):
        """Remove groups/separators that ended up without any real content."""
        for child in list(node):
            self._prune_empty_nodes(child)
            if child.tag == "separator" or (child.tag == "group" and not len(child)):
                node.remove(child)

    @api.model
    def _build_spec_view_fragment(self, spec_prefix, extra_skip_fields=None):
        generated_fields = set()
        # The root_container will be the main group for this spec's fields
        root_container = E.group()

        if hasattr(self, f"_{spec_prefix}_stacking_mixin"):
            stacking_settings_attr = (
                f"_{spec_prefix}_spec_settings"  # General convention
            )
            stacking_settings_val = getattr(self, stacking_settings_attr, None)
            if not stacking_settings_val:  # Fallback to older individual attributes
                stacking_settings_val = {
                    "odoo_module": getattr(self, f"_{spec_prefix}_odoo_module", None),
                    "stacking_mixin": getattr(
                        self, f"_{spec_prefix}_stacking_mixin", None
                    ),
                    "stacking_points": getattr(
                        self, f"_{spec_prefix}_stacking_points", {}
                    ),
                    "stacking_skip_paths": getattr(
                        self, f"_{spec_prefix}_stacking_skip_paths", []
                    ),
                    "stacking_force_paths": getattr(
                        self, f"_{spec_prefix}_stacking_force_paths", []
                    ),
                }

            if (
                not stacking_settings_val
                or not stacking_settings_val.get("stacking_mixin")
                or not stacking_settings_val.get("odoo_module")
            ):
                _logger.error(
                    f"StackedModel {self._name} misconfigured for spec_prefix {spec_prefix}. Missing stacking_mixin or odoo_module for spec settings."
                )
                return None, generated_fields

            start_node_abstract_name = stacking_settings_val["stacking_mixin"]
            start_node_cls = self.env[start_node_abstract_name]
            # Path prefix for the root of the stacked structure
            path_prefix_start = start_node_abstract_name.split(".")[-1]

            self._recursive_build_view_arch(
                spec_prefix,
                self,
                start_node_cls,
                root_container,
                generated_fields,
                stacking_settings_val,
                path_prefix_start,
                depth=0,
                extra_skip_fields=extra_skip_fields,
            )
        else:  # Not a StackedModel, or no stacking_mixin defined for this prefix
            schema_part = spec_prefix.rstrip("0123456789")
            spec_model_name_to_build = None
            if self._name.startswith(f"{schema_part}."):  # Is it a direct spec model?
                spec_model_name_to_build = self._name
            else:  # Is it injected into another model?
                for base_name in getattr(self, "_inherit", []):
                    if isinstance(base_name, str) and base_name.startswith(
                        f"{schema_part}."
                    ):
                        spec_model_name_to_build = base_name
                        break

            if spec_model_name_to_build:
                start_node_cls = self.env[spec_model_name_to_build]
                path_prefix_start = spec_model_name_to_build.split(".")[-1]
                self._recursive_build_view_arch(
                    spec_prefix,
                    self,
                    start_node_cls,
                    root_container,
                    generated_fields,
                    None,
                    path_prefix_start,
                    depth=0,  # No stacking_settings for this path
                    extra_skip_fields=extra_skip_fields,
                )
            else:
                _logger.warning(
                    f"Could not determine starting spec node for {self._name} and prefix {spec_prefix} in _build_spec_view_fragment."
                )
                return None, generated_fields

        self._prune_empty_nodes(root_container)
        if not list(
            root_container
        ):  # Check if any actual content (fields, groups) was added
            _logger.debug(
                f"SpecViewMixin: Root container for fragment is empty for {self._name}, prefix {spec_prefix}."
            )
            return None, generated_fields
        return root_container, generated_fields

    @api.model
    def _recursive_build_view_arch(
        self,
        spec_prefix,
        concrete_model_cls,
        current_spec_node_cls,
        view_parent_node,
        generated_fields,
        stacking_settings,
        path_prefix,
        depth,  # path_prefix is like 'purchaseordertype' or 'purchaseordertype.items'
        extra_skip_fields=None,
    ):
        _logger.debug(
            f"RECURSIVE_VIEW_BUILD: concrete={concrete_model_cls._name}, spec_node={current_spec_node_cls._name}, path_prefix={path_prefix}, depth={depth}"
        )
        path_group = concrete_model_cls._spec_view_path_group(spec_prefix, path_prefix)
        field_settings_for_prefix = concrete_model_cls._get_spec_view_field_settings(
            spec_prefix
        )
        readonly_default = concrete_model_cls._is_spec_view_readonly(spec_prefix)

        # Check for custom XML override for the entire current path_prefix (logical group)
        custom_xml_str_for_group_path = (
            concrete_model_cls._get_spec_view_custom_xml_override(
                spec_prefix, path_prefix
            )
        )
        if custom_xml_str_for_group_path:
            _logger.info(
                f"OVERRIDE_GROUP_PATH: Applying custom XML for group path: {path_prefix} in {concrete_model_cls._name}"
            )
            try:
                custom_group_node = etree.fromstring(custom_xml_str_for_group_path)
                for f_node in custom_group_node.xpath(
                    ".//field"
                ):  # Get all descendant fields from override
                    if f_node.get("name"):
                        generated_fields.add(f_node.get("name"))
                if path_group:
                    custom_group_node.set("groups", path_group)

                # Append the custom node (which should be a group or similar container)
                view_parent_node.append(custom_group_node)
                return  # Entire content for this path_prefix is handled by custom XML
            except etree.XMLSyntaxError as e:
                _logger.error(
                    f"OVERRIDE_GROUP_PATH: Error parsing XML for path {path_prefix} in {concrete_model_cls._name}: {e}. Falling back."
                )

        # Ensure abstract model fields are available
        if (
            not current_spec_node_cls._fields
            and current_spec_node_cls._name != concrete_model_cls._name
        ):
            try:
                abstract_model_in_registry = self.env.registry.models.get(
                    current_spec_node_cls._name
                )
                if (
                    abstract_model_in_registry
                    and not abstract_model_in_registry._fields_setup
                ):
                    current_spec_node_cls._setup_fields()
            except Exception as e:
                _logger.error(
                    f"Failed to ensure fields setup for {current_spec_node_cls._name} during view gen: {e}"
                )

        fields_on_current_line = 0
        MAX_FIELDS_PER_LINE = 2
        skip_fields = concrete_model_cls._get_spec_view_skip_fields(spec_prefix) | set(
            extra_skip_fields or ()
        )
        field_items = [
            item
            for item in current_spec_node_cls._fields.items()
            if item[0] not in skip_fields
        ]

        for idx, (field_name_on_spec_node, field_obj_on_spec_node) in enumerate(
            field_items
        ):
            if (
                not field_name_on_spec_node.startswith(spec_prefix + "_")
                or f"{spec_prefix}_choice" in field_name_on_spec_node
            ):  # Skip choice selectors
                continue

            actual_field_name_on_concrete = field_name_on_spec_node
            field_obj_on_concrete = concrete_model_cls._fields.get(
                actual_field_name_on_concrete
            )
            clean_field_name_for_path = actual_field_name_on_concrete[
                len(spec_prefix) + 1 :
            ]  # e.g. "items" from "poxsd10_items"
            current_field_path = f"{path_prefix}.{clean_field_name_for_path}"  # e.g. "purchaseordertype.items"
            field_group = concrete_model_cls._spec_view_path_group(
                spec_prefix, current_field_path
            )
            field_view_config = field_settings_for_prefix.get(
                actual_field_name_on_concrete, {}
            )
            original_comodel_name_on_spec = field_obj_on_spec_node.comodel_name

            # Check for custom XML override for THIS SPECIFIC FIELD's representation (current_field_path)
            custom_field_render_xml_str = (
                concrete_model_cls._get_spec_view_custom_xml_override(
                    spec_prefix, current_field_path
                )
            )
            if custom_field_render_xml_str:
                _logger.info(
                    f"OVERRIDE_FIELD_RENDER: Applying custom XML for field path: {current_field_path}"
                )
                try:
                    custom_field_node = etree.fromstring(custom_field_render_xml_str)
                    for f_node_in_custom in custom_field_node.xpath(
                        ".//field"
                    ):  # Add fields from custom node
                        if f_node_in_custom.get("name"):
                            generated_fields.add(f_node_in_custom.get("name"))
                    if field_group:
                        custom_field_node.set("groups", field_group)
                    view_parent_node.append(
                        custom_field_node
                    )  # Append the custom rendering for this field
                    fields_on_current_line = (
                        0  # Assume custom XML handles its own layout
                    )
                    continue  # Processed this field with custom XML, move to next
                except etree.XMLSyntaxError as e:
                    _logger.error(
                        f"OVERRIDE_FIELD_RENDER: Error parsing XML for {current_field_path}: {e}. Falling back."
                    )

            is_field_stacked_by_config = bool(
                stacking_settings
                and field_name_on_spec_node
                in stacking_settings.get("stacking_points", {})
                and original_comodel_name_on_spec
            )
            if is_field_stacked_by_config:
                _logger.info(
                    f"STACKED_FIELD_CONTENT: Processing '{field_name_on_spec_node}' (path: {current_field_path}) as stacked content for {concrete_model_cls._name}"
                )
                if fields_on_current_line > 0:
                    view_parent_node.append(E.newline())
                    fields_on_current_line = 0

                group_label = field_view_config.get("string") or (
                    getattr(field_obj_on_concrete, "string", False)
                    or clean_field_name_for_path.capitalize()
                )
                inner_group_for_stack = E.group(string=group_label, colspan="4")
                self._apply_common_field_attrs(
                    inner_group_for_stack, field_view_config, None
                )  # Apply config to group itself
                if field_group:
                    inner_group_for_stack.set("groups", field_group)
                view_parent_node.append(inner_group_for_stack)

                stacked_abstract_spec_model_cls = self.env[
                    original_comodel_name_on_spec
                ]
                self._recursive_build_view_arch(
                    spec_prefix,
                    concrete_model_cls,
                    stacked_abstract_spec_model_cls,
                    inner_group_for_stack,
                    generated_fields,
                    stacking_settings,
                    current_field_path,  # This path (e.g. purchaseordertype.items) is now the path_prefix for the content
                    depth + 1,
                    extra_skip_fields=extra_skip_fields,
                )
                fields_on_current_line = 0
                continue

            if not field_obj_on_concrete:
                # A StackedModel flattens the required groups of the schema
                # into one table: the m2o of the abstract node does not exist
                # on the concrete model, but its CHILDREN do (with the same
                # prefix). Recurse into the spec child and render its fields
                # in place instead of dropping the whole subtree.
                child_spec_name = original_comodel_name_on_spec
                if child_spec_name and child_spec_name in self.env:
                    child_spec = self.env[child_spec_name]
                    child_has_fields = any(
                        name.startswith(f"{spec_prefix}_")
                        and name in concrete_model_cls._fields
                        for name in child_spec._fields
                    )
                    if child_has_fields:
                        self._recursive_build_view_arch(
                            spec_prefix,
                            concrete_model_cls,
                            child_spec,
                            view_parent_node,
                            generated_fields,
                            stacking_settings,
                            current_field_path,
                            depth + 1,
                            extra_skip_fields=extra_skip_fields,
                        )
                        continue
                _logger.debug(
                    f"Field {actual_field_name_on_concrete} (from spec {current_spec_node_cls._name}) not on concrete model {concrete_model_cls._name}. Skipping."
                )
                continue

            # A spec field overridden as a related field of the model aliases
            # another field: the source field is the place to edit it, so keep
            # the alias out of the generated page instead of duplicating it.
            if getattr(field_obj_on_concrete, "related", False):
                _logger.debug(
                    f"Related field {actual_field_name_on_concrete} skipped in the generated view."
                )
                continue

            # Non-stored computed fields may be computed only for their own
            # document type (or depend on the form context); reading the
            # combined form would evaluate them on every document type.
            # Stored computed fields are safe to display read-only.
            if (
                getattr(field_obj_on_concrete, "compute", False)
                and not field_obj_on_concrete.store
            ):
                _logger.debug(
                    f"Non-stored computed field {actual_field_name_on_concrete} skipped in the generated view."
                )
                continue

            actual_comodel_name_on_concrete = (
                get_concrete_model_name(self.env, original_comodel_name_on_spec)
                if original_comodel_name_on_spec
                else None
            )

            # Default rendering for fields if not overridden or stacked
            if (
                field_obj_on_concrete.type == "one2many"
                and actual_comodel_name_on_concrete
            ):
                _logger.debug(
                    f"O2M_FIELD: Rendering '{actual_field_name_on_concrete}'. Path: {current_field_path}"
                )
                if fields_on_current_line > 0:
                    view_parent_node.append(E.newline())
                    fields_on_current_line = 0
                generated_fields.add(actual_field_name_on_concrete)
                o2m_field_node = E.field(
                    name=actual_field_name_on_concrete, colspan="4"
                )
                o2m_line_model = self.env[actual_comodel_name_on_concrete]
                o2m_tree = E.list()
                # The line model may be a plain concrete model created by
                # _register_remaining_schema_models_hook (no SpecViewMixin):
                # fall back to a flat form instead of crashing.
                if hasattr(o2m_line_model, "_build_default_spec_form_arch"):
                    o2m_line_form_arch_str = o2m_line_model.with_context(
                        spec_prefix=spec_prefix, spec_view_processed=True
                    )._build_default_spec_form_arch(spec_prefix)  # no recursion
                else:
                    o2m_line_form_arch_str = self._flat_form_arch(o2m_line_model)
                o2m_line_form_node = etree.fromstring(o2m_line_form_arch_str)
                line_field_count_tree = 0
                MAX_O2M_TREE_FIELDS = 4
                if (
                    o2m_line_model._rec_name
                    and o2m_line_model._rec_name in o2m_line_model._fields
                    and o2m_line_model._fields[o2m_line_model._rec_name].type
                    not in ["one2many", "many2many", "binary"]
                ):
                    o2m_tree.append(E.field(name=o2m_line_model._rec_name))
                    line_field_count_tree += 1
                for line_fname, line_fobj in o2m_line_model._fields.items():
                    if line_fname == o2m_line_model._rec_name:
                        continue
                    # The inverse many2one back to the parent is not content.
                    if line_fobj.comodel_name == self._name:
                        continue
                    if (
                        not line_fobj.automatic
                        and line_fobj.store
                        and line_fobj.type not in ["one2many", "many2many", "binary"]
                        and not line_fname.startswith(spec_prefix + "_choice")
                    ):
                        if line_field_count_tree < MAX_O2M_TREE_FIELDS:
                            o2m_tree.append(E.field(name=line_fname))
                            line_field_count_tree += 1
                if line_field_count_tree == 0 and "id" in o2m_line_model._fields:
                    o2m_tree.append(E.field(name="id"))
                o2m_field_node.append(o2m_tree)
                o2m_field_node.append(o2m_line_form_node)
                self._apply_common_field_attrs(
                    o2m_field_node, field_view_config, field_obj_on_concrete
                )
                self._apply_spec_view_readonly_default(
                    o2m_field_node, field_view_config, readonly_default
                )
                if field_group:
                    o2m_field_node.set("groups", field_group)
                view_parent_node.append(o2m_field_node)
                fields_on_current_line = 0
                continue

            elif (
                field_obj_on_concrete.type == "many2one"
                and actual_comodel_name_on_concrete
            ):
                _logger.debug(
                    f"M2O_FIELD: Rendering '{actual_field_name_on_concrete}'. Path: {current_field_path}"
                )
                generated_fields.add(actual_field_name_on_concrete)
                m2o_field_node = E.field(name=actual_field_name_on_concrete)
                self._apply_common_field_attrs(
                    m2o_field_node, field_view_config, field_obj_on_concrete
                )
                self._apply_spec_view_readonly_default(
                    m2o_field_node, field_view_config, readonly_default
                )
                if field_group:
                    m2o_field_node.set("groups", field_group)
                view_parent_node.append(m2o_field_node)
                fields_on_current_line += 1

            elif field_obj_on_concrete.type not in [
                "binary",
                "reference",
                "serialized",
                "one2many",
                "many2many",
            ]:  # Simple fields
                _logger.debug(
                    f"SIMPLE_FIELD: Rendering '{actual_field_name_on_concrete}'. Path: {current_field_path}"
                )
                generated_fields.add(actual_field_name_on_concrete)
                simple_field_node = E.field(name=actual_field_name_on_concrete)
                # The leiaute says which of its fields are mandatory, and the
                # form should say the same (a generated field carries
                # xsd_required but Odoo's required stays False, because a
                # database not-null would break the partial saves).
                # Members of an xs:choice are skipped: the schema is satisfied
                # by one alternative, not by all of them.
                if getattr(
                    field_obj_on_spec_node, "xsd_required", False
                ) and not getattr(field_obj_on_spec_node, "xsd_choice_required", False):
                    simple_field_node.set("required", "1")
                if field_obj_on_concrete.type in (
                    "text",
                    "html",
                ) and not field_view_config.get("colspan"):
                    simple_field_node.set("colspan", "4")
                self._apply_common_field_attrs(
                    simple_field_node, field_view_config, field_obj_on_concrete
                )
                self._apply_spec_view_readonly_default(
                    simple_field_node, field_view_config, readonly_default
                )
                if field_group:
                    simple_field_node.set("groups", field_group)
                view_parent_node.append(simple_field_node)
                fields_on_current_line += 1

            is_last_field_in_node = idx == len(field_items) - 1
            if (
                fields_on_current_line >= MAX_FIELDS_PER_LINE
                and not is_last_field_in_node
            ):
                view_parent_node.append(E.newline())
                fields_on_current_line = 0

    def _apply_common_field_attrs(self, lxml_node, field_view_config, field_obj):
        """Apply the ``_<prefix>_view_field_settings`` of a field or group.

        Static attributes (``widget``, ``placeholder``, ``string``...) are
        copied as is; the Odoo 18 modifiers (``invisible``, ``readonly``,
        ``required``) take either a boolean or a python expression evaluated by
        the web client.
        """
        for static_attr_name in (
            "widget",
            "options",
            "placeholder",
            "nolabel",
            "colspan",
            "string",
            "help",
            "sum",
            "avg",
        ):
            if static_attr_name in field_view_config:
                lxml_node.set(
                    static_attr_name, str(field_view_config[static_attr_name])
                )

        for modifier_name in ("invisible", "readonly", "required"):
            if modifier_name not in field_view_config:
                continue
            val = field_view_config[modifier_name]
            if val is True:
                val = "1"
            elif val is False:
                val = "0"
            lxml_node.set(modifier_name, str(val))

        if (
            field_obj
            and field_obj.required
            and not lxml_node.get("required")
            and field_view_config.get("required") not in ("0", False)
        ):
            lxml_node.set("required", "1")

    # Class attributes a consumer overrides to tune the generated list view:
    # fields whose name ends with an envelope fragment say nothing in a list and
    # are left out; identifying fragments rank the columns, most telling first
    # (e.g. "nm", "cpf", "dt"); extra fields are always appended.
    _spec_view_envelope_fields = ()
    _spec_view_identifying_fragments = ()
    _spec_view_list_extra_fields = ()

    def _spec_view_list_rank(self, name):
        """Priority of a field as a list column, plus whether it is mandatory."""
        fragments = self._spec_view_identifying_fragments
        for index, fragment in enumerate(fragments):
            if fragment in name:
                return index, not getattr(self._fields[name], "xsd_required", False)
        return (
            len(fragments),
            not getattr(self._fields[name], "xsd_required", False),
        )

    @api.model
    def _get_default_spec_tree_view_arch(self, spec_prefix):
        """Columns of the generated list view, most useful first.

        A generated model carries hundreds of leiaute fields and the schema
        order puts the transmission envelope first, which says nothing about a
        record. The order here is: what the model declares in
        ``_spec_view_list_fields``, then the mandatory fields of this level, then
        the ones whose name identifies the record.
        """
        tree = E.list()
        limit = 6
        added = []
        explicit = getattr(self, "_spec_view_list_fields", None)
        if explicit:
            candidates = [name for name in explicit if name in self._fields]
        else:
            candidates = []
            for name, field in self._fields.items():
                if (
                    not name.startswith(spec_prefix + "_")
                    or field.automatic
                    or not field.store
                    or field.type in ("one2many", "many2many", "binary", "html", "text")
                    or name.startswith(spec_prefix + "_choice")
                    or any(
                        name.endswith(fragment)
                        for fragment in self._spec_view_envelope_fields
                    )
                ):
                    continue
                candidates.append(name)
            # mandatory first, then the identifying ones, then the rest
            candidates.sort(key=self._spec_view_list_rank)

        used_ranks = set()
        last_rank = len(self._spec_view_identifying_fragments)
        for name in candidates:
            if len(added) >= limit:
                break
            if name in added:
                continue
            rank = self._spec_view_list_rank(name)[0]
            # one column per kind: a list with four dates helps nobody
            if rank != last_rank and rank in used_ranks:
                continue
            used_ranks.add(rank)
            tree.append(E.field(name=name))
            added.append(name)
        for extra in self._spec_view_list_extra_fields:
            if extra in self._fields:
                tree.append(E.field(name=extra))
        if not added:
            for fallback in (self._rec_name, "name", "id"):
                if fallback and fallback in self._fields:
                    tree.append(E.field(name=fallback))
                    break
        return etree.tostring(tree, encoding="unicode")

    @classmethod
    def _create_default_spec_views(cls, env, module_name):
        if not hasattr(cls, "_spec_prefix"):
            _logger.warning(
                f"Model {cls._name} lacks _spec_prefix method, cannot auto-create default views."
            )
            return

        try:
            model_instance = env[cls._name]
        except KeyError:
            _logger.error(
                f"Model {cls._name} not found in registry during _create_default_spec_views. Skipping."
            )
            return

        spec_prefix_val = model_instance._spec_prefix()
        if not spec_prefix_val:
            _logger.warning(
                f"Cannot determine spec_prefix for {cls._name}, skipping default view creation."
            )
            return

        view_model = env["ir.ui.view"]
        form_view_name = f"{cls._name.replace('.', '_')}.form.default.spec.auto"
        tree_view_name = f"{cls._name.replace('.', '_')}.list.default.spec.auto"

        if not view_model.search_count(
            [("name", "=", form_view_name), ("model", "=", cls._name)]
        ):
            form_arch_str = model_instance._build_default_spec_form_arch(
                spec_prefix_val
            )
            form_view_vals = {
                "name": form_view_name,
                "model": cls._name,
                "arch": form_arch_str,
                "type": "form",
                "priority": 99,
            }
            view_model.create(form_view_vals)
            _logger.info(
                f"Created default form view {form_view_name} for model {cls._name}."
            )
        else:
            _logger.info(
                f"Default form view {form_view_name} already exists for model {cls._name}."
            )

        if not view_model.search_count(
            [("name", "=", tree_view_name), ("model", "=", cls._name)]
        ):
            tree_arch_str = model_instance._get_default_spec_tree_view_arch(
                spec_prefix_val
            )
            tree_view_vals = {
                "name": tree_view_name,
                "model": cls._name,
                "arch": tree_arch_str,
                "type": "list",
                "priority": 99,
            }
            view_model.create(tree_view_vals)
            _logger.info(
                f"Created default tree view {tree_view_name} for model {cls._name}."
            )
        else:
            _logger.info(
                f"Default tree view {tree_view_name} already exists for model {cls._name}."
            )

    @api.model
    def _build_default_spec_form_arch(self, spec_prefix):
        doc = E.form()
        form_title = self._description or self._name
        doc.set("string", form_title)
        sheet = E.sheet()
        doc.append(sheet)

        spec_arch_fragment, _ = self._build_spec_view_fragment(spec_prefix)

        if spec_arch_fragment is not None and list(spec_arch_fragment):
            if spec_arch_fragment.tag == "group":
                spec_arch_fragment.set("col", "4")
                if not spec_arch_fragment.get("string"):
                    # Use the title from _get_spec_view_page_title for the main fragment group
                    spec_arch_fragment.set(
                        "string", self._get_spec_view_page_title(spec_prefix)
                    )
            sheet.append(spec_arch_fragment)
        else:
            main_group = E.group(col="4")
            # Use the title from _get_spec_view_page_title for the fallback group
            main_group.set("string", self._get_spec_view_page_title(spec_prefix))
            rec_name_to_use = (
                self._rec_name
                if self._rec_name and self._rec_name in self._fields
                else None
            )
            if not rec_name_to_use and "name" in self._fields:
                rec_name_to_use = "name"
            if not rec_name_to_use and "id" in self._fields:
                rec_name_to_use = "id"

            if rec_name_to_use:
                main_group.append(E.field(name=rec_name_to_use))
            else:
                main_group.append(
                    E.label(string=_("No displayable fields configured."))
                )
            sheet.append(main_group)

        return self._balance_form_arch(etree.tostring(doc, encoding="unicode"))
