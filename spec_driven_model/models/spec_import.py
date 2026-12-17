# Copyright 2019-2020 Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).

import dataclasses
import inspect
import itertools
import logging
import re
from datetime import datetime
from enum import Enum

from odoo import Command, _, api, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


tz_datetime = re.compile(r".*[-+]0[0-9]:00$")


class SpecMixinImport(models.AbstractModel):
    _name = "spec.mixin_import"
    _description = """
    A recursive Odoo object builder that works along with the
    xsdata object builder from the parsed XML.
    Here we take into account the concrete Odoo objects where the schema
    mixins where injected and possible matcher or builder overrides.
    """

    @api.model
    def build_from_binding(self, spec_schema, spec_version, binding, dry_run=False):
        """
        Build an instance of an Odoo Model from a pre-populated
        Python binding object. Binding object such as the ones generated using
        xsdata can indeed be automatically populated from an XML file.
        This build method bridges the gap to build the Odoo object.

        It uses a pre-order tree traversal of the Python bindings and for each
        sub-binding (or node) it sees what is the corresponding Odoo model to map.

        Build can persist the object or just return a new instance
        depending on the dry_run parameter.

        Defaults values and control options are meant to be passed in the context.
        """
        # A mutable list threaded through the context so that every related
        # record created (or skipped) while building the object is collected
        # here, in the order it happened, for an audit trail posted once at
        # the end (see _spec_import_finalize).
        events = self.env.context.get("spec_import_events")
        if events is None:
            events = []
        self = self.with_context(
            spec_schema=spec_schema,
            spec_version=spec_version,
            dry_run=dry_run,
            spec_import_events=events,
        )
        self._register_hook()
        model = self._get_concrete_model(self._name)
        attrs = model.build_attrs(binding)
        if dry_run:
            return model.new(attrs)
        record = model.create(attrs)
        record._spec_import_finalize(events)
        return record

    def _spec_import_finalize(self, events):
        """Template hook called once on the record created by
        :meth:`build_from_binding`.

        ``events`` is the list of ``{model, kind, res_id}`` entries accumulated
        during the import: ``kind`` is ``created`` when a related record was
        created on the fly, ``skipped`` when creation was forbidden and the
        many2one was left empty (the historical 'skip' action), or ``warning``
        when a module-specific import override reported a degraded value (see
        ``_spec_import_warning``).

        It dispatches to :meth:`_spec_import_audit` and
        :meth:`_spec_import_review` so that independent modules can extend the
        import without depending on each other. Each concern owns its own hook
        (audit trail vs. validation flag) rather than piling both behaviours
        into a single method.
        """
        self._spec_import_audit(events)
        self._spec_import_review(events)

    def _spec_import_audit(self, events):
        """Post an audit trail of the import (e.g. a chatter message on the
        imported record, ``self``). No-op by default; overridden by the module
        that owns the chatter of the record."""
        return

    def _spec_import_review(self, events):
        """Flag the created/skipped records (or the imported record, ``self``)
        for review. No-op by default; overridden by a validation module."""
        return

    def _spec_import_record_event(self, model, kind, res_id, rec_dict):
        """Accumulate one create/skip event into the audit list threaded in the
        context by :meth:`build_from_binding`.

        ``rec_dict`` is passed so that consumers overriding this method may
        react to what was searched/received; it is intentionally NOT stored in
        the event itself to keep the audit trail small.
        """
        if self.env.context.get("dry_run"):
            return
        events = self.env.context.get("spec_import_events")
        if events is None:
            return
        events.append(
            {
                "model": model._name,
                "kind": kind,
                "res_id": res_id or 0,
            }
        )

    def _spec_import_warning(self, message):
        """Record a human-readable warning in the import audit trail.

        Specific import overrides (for instance the NFe line tax / NCM
        mapping) can detect situations the generic spec layer cannot know
        about: a declared tax with no matching fiscal tax, an unknown NCM
        replaced by another value, ... Instead of staying silent, they call
        this hook so the message is rendered in the chatter audit trail and
        the import is flagged for review like any other import event.
        """
        if self.env.context.get("dry_run"):
            return
        events = self.env.context.get("spec_import_events")
        if events is None:
            return
        events.append(
            {
                "model": False,
                "kind": "warning",
                "res_id": 0,
                "message": message,
            }
        )

    @api.model
    def build_attrs(self, node, path="", defaults_model=None):
        """
        Build a new odoo model instance from a Python binding element or
        sub-element. Iterates over the binding fields to populate the Odoo fields.
        """
        vals = {}
        for fname, fspec in node.__dataclass_fields__.items():
            self._build_attr(node, self._fields, vals, path, (fname, fspec))
        vals = self._prepare_import_dict(vals, defaults_model=defaults_model)
        return vals

    @api.model
    def _build_attr(self, node, fields, vals, path, attr):
        """
        Build an Odoo field from a binding attribute.
        """
        value = getattr(node, attr[0])
        if value is None or value == []:
            return False
        prefix = f"{self._spec_prefix()}"
        key = f"{prefix}_{attr[1].metadata.get('name', attr[0])}"
        child_path = f"{path}.{key}"

        # Is attr a xsd SimpleType or a ComplexType? Value-driven dispatch:
        # classify from the runtime binding value instead of the field
        # annotation. xsdata changed its annotation format several times
        # (typing.List[ForwardRef('Foo.Bar')], then PEP 585 list['Foo.Bar']
        # with bare string forward refs, then PEP 563 postponed evaluation
        # turning every field.type into a plain string); the runtime values
        # are stable across all these generator changes, so introspecting
        # them keeps the import working for any xsdata version. A non-empty
        # list of dataclasses is an o2m, a plain dataclass is an m2o,
        # anything else (including repeated simple values such as the
        # list[str] NVE field) is a SimpleType.
        if isinstance(value, list):
            items = [li for li in value if li]
            is_list = bool(items) and dataclasses.is_dataclass(items[0])
            is_complex = is_list
        else:
            items = None
            is_list = False
            is_complex = dataclasses.is_dataclass(value)

        if not is_complex:
            # SimpleType
            if isinstance(value, Enum):
                value = value.value
            if fields.get(key) and fields[key].type == "datetime":
                if "T" in value:
                    if tz_datetime.match(value):
                        old_value = value
                        value = old_value[:19]
                        # TODO see python3/pysped/xml_sped/base.py#L692
                    value = datetime.strptime(value, "%Y-%m-%dT%H:%M:%S")
            vals[key] = value

        else:
            # ComplexType: use the qualified binding class name of the
            # runtime value (e.g. "Tnfe.InfNfe.Det"), which is what the
            # xsdata-odoo generated abstract models are keyed on.
            binding_value = items[0] if is_list else value
            binding_type = type(binding_value).__qualname__

            # ComplexType
            if fields.get(key) and fields[key].related:
                if fields[key].readonly and fields[key].type == "many2one":
                    return False  # ex: don't import NFe infRespTec
                # example: company.nfe40_enderEmit related on partner_id
                # then we need to set partner_id, not nfe40_enderEmit
                if isinstance(fields[key].related, list):
                    key = fields[key].related[-1]  # -1 works with _inherits
                else:
                    key = fields[key].related
                comodel_name = fields[key].comodel_name
                comodel = self._get_concrete_model(comodel_name)
            else:
                comodel = self._comodel_from_binding_type(binding_type)

            if comodel is None:  # example skip ICMS100 class
                return

            if is_list:
                # o2m
                lines = []
                for line in items:
                    line_vals = comodel.build_attrs(
                        line, path=child_path, defaults_model=comodel
                    )
                    lines.append(Command.create(line_vals))
                vals[key] = lines
            else:
                # m2o
                comodel_vals = comodel.build_attrs(value, path=child_path)
                child_defaults = self._extract_related_values(vals, key)

                comodel_vals.update(child_defaults)
                self._build_many2one(
                    comodel, vals, comodel_vals, key, value, child_path
                )

    @api.model
    def _comodel_from_binding_type(self, binding_type):
        """
        The binding_type is a full binding name. But it can be too long.
        So in xsdata-odoo, when generating the corresponding abstract models,
        we figure out the a minimal subset of the full binding_type name that is
        both minimal and unique. For polymorphic schemas like Brazilian CT-e or MDF-e,
        this minimal Odoo abstract unique model is not trivial and for a given binding,
        we can try different combo of binding_type subsets until we eventually find the
        Odoo model where it is mapped. This is what this method does.
        """

        def _comodel_from_model_suffix(model_suffix):
            comodel_name = "{}.{}.{}".format(
                self._context["spec_schema"],
                self._context["spec_version"].replace(".", "")[0:2],
                model_suffix,
            )
            return self._get_concrete_model(comodel_name)

        clean_type = binding_type.lower()
        parts = clean_type.split(".")
        if len(parts) <= 1:
            return _comodel_from_model_suffix(clean_type)

        first = parts[0]
        last = parts[-1]
        middle = parts[1:-1]

        all_combos = []

        # Loop through all possible lengths for the middle part combinations
        # (from 0 to all of them)
        for i in range(len(middle) + 1):
            # Get all combinations of the middle parts for a given length
            for combo in itertools.combinations(middle, i):
                # Create the new string by joining the first part,
                # the current combination, and the last part
                new_string = "_".join([first] + list(combo) + [last])
                all_combos.append(new_string)

        all_combos.append(last)
        for model_suffix in all_combos:
            comodel = _comodel_from_model_suffix(model_suffix)
            if comodel is not None:
                return comodel
        return None

    @api.model
    def _build_many2one(self, comodel, vals, comodel_vals, key, value, path):
        if comodel._name == self._name:
            # stacked m2o
            vals.update(comodel_vals)
        else:
            vals[key] = comodel.match_or_create_m2o(comodel_vals, vals)

    @api.model
    def _extract_related_values(self, vals, key):
        """
        Example: prepare nfe40_enderEmit partner legal_name and name
        by reading nfe40_xNome and nfe40_xFant on nfe40_emit
        """
        key_vals = {}
        for k, v in self._fields.items():
            if (
                hasattr(v, "related")
                and hasattr(v.related, "__len__")
                and len(v.related) == 2
                and v.related[0] == key
                and vals.get(k) is not None
            ):
                key_vals[v.related[1]] = vals[k]
        return key_vals

    @api.model
    def _prepare_import_dict(
        self, vals, model=None, parent_dict=None, defaults_model=False
    ):
        """
        Set non computed field values based on XML values if required.
        NOTE: this is debatable if we could use an api multi with values in
        self instead of the vals dict. Then that would be like when new()
        is used in account_invoice or sale_order before playing some onchanges
        """
        if model is None:
            model = self

        vals = {k: v for k, v in vals.items() if k in self._fields.keys()}

        related_many2ones = {}
        fields = model._fields
        field_prefix = f"{self._spec_prefix()}_"
        for k, v in fields.items():
            # select schema choices for a friendly UI:
            if k.startswith(f"{field_prefix}choice"):
                for item in v.selection or []:
                    if vals.get(item[0]) not in [None, []]:
                        vals[k] = item[0]
                        break

            # reverse map related fields as much as possible
            elif v.related is not None and vals.get(k) is not None:
                if not hasattr(v, "__len__"):
                    related = v.related.split(".")
                else:
                    related = v.related
                if len(related) == 1:
                    vals[related[0]] = vals.get(k)
                elif len(related) == 2 and k.startswith(field_prefix):
                    related_m2o = related[0]
                    # don't mess with _inherits write system
                    if not any(related_m2o == i[1] for i in model._inherits.items()):
                        key_vals = related_many2ones.get(related_m2o, {})
                        key_vals[related[1]] = vals.get(k)
                        related_many2ones[related_m2o] = key_vals

        # now we deal with the related m2o with compound related
        # (example: create Nfe lines product)
        for related_m2o, sub_val in related_many2ones.items():
            comodel_name = fields[related_m2o].comodel_name
            comodel = model._get_concrete_model(comodel_name)
            related_many2ones = model._verify_related_many2ones(related_many2ones)
            if hasattr(comodel, "match_or_create_m2o"):
                vals[related_m2o] = comodel.match_or_create_m2o(sub_val, vals)
            else:  # search res.country with Brasil for instance
                vals[related_m2o] = model.match_or_create_m2o(sub_val, vals, comodel)

        if defaults_model is not None:
            defaults = defaults_model.with_context(
                record_dict=vals,
                parent_dict=parent_dict,
            ).default_get(
                [
                    f
                    for f, v in defaults_model._fields.items()
                    if v.type not in ["binary", "integer", "float", "monetary"]
                    and v.name not in vals.keys()
                ]
            )
            vals.update(defaults)
            # NOTE: also eventually load default values from the context?
        return vals

    @api.model
    def _verify_related_many2ones(self, related_many2ones):
        return related_many2ones

    @api.model
    def match_record(self, rec_dict, parent_dict, model=None):
        """
        Inspired from match_* methods from
        https://github.com/OCA/edi/blob/11.0/base_business_document_import
        /models/business_document_import.py
        """
        if model is None:
            model = self
        spec_schema = self._context["spec_schema"]
        spec_mixin = self.env.get(f"spec.mixin.{spec_schema}")
        default_key = [model._rec_name or "name"]
        search_keys = f"_{spec_schema}_search_keys"
        m2o_search_keys = f"_{spec_schema}_m2o_search_keys"
        # search keys declared by the schema module on its schema mixin
        # (spec.mixin.<schema>, e.g. spec.mixin.nfe in l10n_br_nfe_spec), so
        # per-comodel override files (res_city.py, ...) are not needed
        declared = getattr(spec_mixin, m2o_search_keys, {}).get(model._name)
        if declared:
            keys = declared + default_key
        elif hasattr(model, search_keys):
            keys = getattr(model, search_keys) + default_key
        else:
            keys = [model._rec_name or "name"]
        keys = self._get_aditional_keys(model, rec_dict, keys)
        extra_domain_attr = f"_{spec_schema}_extra_domain"
        m2o_extra_domain = f"_{spec_schema}_m2o_extra_domain"
        declared_domain = getattr(spec_mixin, m2o_extra_domain, {}).get(model._name)
        if declared_domain is not None:
            extra_domain = declared_domain
        else:
            extra_domain = getattr(model, extra_domain_attr, [])
        for key in keys:
            if rec_dict.get(key):
                # TODO enable to build criteria using parent_dict
                # such as state_id when searching for a city
                domain = extra_domain + [(key, "=", rec_dict.get(key))]
                match_ids = model.search(domain)
                if match_ids:
                    if len(match_ids) > 1:
                        _logger.warning(
                            f"!! WARNING more than 1 record found!! model: {model},"
                            f" domain:{domain}"
                        )
                    return match_ids[0].id
        return False

    @api.model
    def _get_aditional_keys(self, model, rec_dict, keys):
        return keys

    @api.model
    def _spec_import_can_create(self, model=None):
        """
        Check the import create policy to decide whether a new record of the
        given model may be created when no existing match is found.

        The policy is driven by context keys set by the import caller:

        * ``spec_create_allowed_models``: if set (a list/tuple of model names),
          ONLY those models can be created; everything else is forbidden.
          This is convenient for go-live imports where you intentionally want
          to create products, partners or even companies.
        * ``spec_create_forbidden_models``: a list/tuple of model names that may
          NEVER be created, or a dict mapping model name -> action where the
          action is ``'skip'`` (leave the m2o unset, historical behaviour) or
          ``'raise'`` (raise a UserError). Convenient for supplier NFe imports
          where you don't want to accidentally create products, countries,
          UoMs etc.

        If neither key is set, the policy defaults to allowing creation (the
        historical behaviour), so the feature is fully backward compatible.
        """
        if model is None:
            model = self
        whitelist = self.env.context.get("spec_create_allowed_models")
        if whitelist is not None:
            return model._name in whitelist
        blacklist = self.env.context.get("spec_create_forbidden_models")
        if blacklist and model._name in blacklist:
            return False
        return True

    @api.model
    def _spec_import_forbidden_action(self, model):
        """Resolve the action to take for a forbidden model.

        ``spec_create_forbidden_models`` may be a dict {model: action} to give
        a per-model action, or a plain list where the global
        ``spec_create_forbidden_action`` context key (default ``'skip'``)
        applies to every entry.
        """
        blacklist = self.env.context.get("spec_create_forbidden_models")
        if isinstance(blacklist, dict):
            return blacklist.get(model._name, "skip")
        return self.env.context.get("spec_create_forbidden_action", "skip")

    @api.model
    def _spec_import_forbidden(self, model, rec_dict):
        """
        Decide what to do when creation is forbidden and no existing match was
        found. The action is resolved via :meth:`_spec_import_forbidden_action`:

        * ``'raise'``: raise a UserError (useful for strict integrations).
        * ``'placeholder'``: set the many2one to a placeholder record when one
          is configured for the model (see :meth:`_spec_import_get_placeholder`);
          otherwise fall back to 'skip'.
        * ``'ignore'``: leave the many2one unset without recording an event;
          useful when a module-specific import override reports the value
          itself (see ``_spec_import_warning``).
        * any other value (default): leave the many2one unset (return False),
          exactly as the historical ``return False`` overrides did.
        """
        action = self._spec_import_forbidden_action(model)
        if action == "raise":
            # Build a diagnostic message explaining what was searched so the
            # user knows which record to create/map manually.
            search_info = self._spec_import_search_info(model, rec_dict)
            raise UserError(
                _(
                    "Import policy forbids creating %(model)s records."
                    " No existing match found.\n"
                    "Searched using: %(search)s\n"
                    "XML values received: %(values)s"
                )
                % {
                    "model": model._description or model._name,
                    "search": search_info,
                    "values": rec_dict,
                }
            )
        if action == "ignore":
            return False
        if action == "placeholder":
            rec_id = self._spec_import_get_placeholder(model)
            if rec_id:
                self._spec_import_record_event(model, "placeholder", rec_id, rec_dict)
                return rec_id
        self._spec_import_record_event(model, "skipped", False, rec_dict)
        return False

    @api.model
    def _spec_import_get_placeholder(self, model=None):
        """Return the id of a placeholder record for ``model``, or ``False``.

        A placeholder is a record a consumer module created once to stand in
        for a missing record, so a required many2one can be set instead of
        leaving it empty. Loose coupling: the consumer defines a
        ``_spec_import_placeholder_id`` method on the concrete target model
        (``product.product``, ``res.partner``, ...); the spec layer stays
        unaware of any placeholder data.
        """
        if model is None:
            return False
        placeholder = getattr(model, "_spec_import_placeholder_id", None)
        if placeholder is None:
            return False
        return placeholder()

    @api.model
    def _spec_import_search_info(self, model, rec_dict):
        """Describe the search that was attempted (keys + extra domain)."""
        parts = []
        spec_schema = self._context.get("spec_schema")
        spec_mixin = self.env.get(f"spec.mixin.{spec_schema}")
        if spec_schema:
            search_keys_attr = f"_{spec_schema}_search_keys"
            m2o_search_keys_attr = f"_{spec_schema}_m2o_search_keys"
            declared = getattr(spec_mixin, m2o_search_keys_attr, {}).get(model._name)
            if declared:
                parts.append(
                    _("keys=%s") % (list(declared) + [model._rec_name or "name"])
                )
            elif hasattr(model, search_keys_attr):
                keys = getattr(model, search_keys_attr)
                parts.append(_("keys=%s") % (list(keys) + [model._rec_name or "name"]))
        extra_domain_attr = f"_{spec_schema}_extra_domain"
        m2o_extra_domain_attr = f"_{spec_schema}_m2o_extra_domain"
        declared_domain = getattr(spec_mixin, m2o_extra_domain_attr, {}).get(
            model._name
        )
        if declared_domain is not None:
            parts.append(_("extra_domain=%s") % declared_domain)
        elif hasattr(model, extra_domain_attr):
            parts.append(_("extra_domain=%s") % getattr(model, extra_domain_attr))
        if not parts:
            parts.append(_("key=%s") % (model._rec_name or "name"))
        return ", ".join(parts)

    @api.model
    def match_or_create_m2o(self, rec_dict, parent_dict, model=None):
        """
        Often the parent_dict can be used to refine the search.
        Passing the model makes it possible to override without inheriting
        from this mixin.
        """
        # TODO log things in chatter like in base_business_document_import
        if model is None:
            model = self
        if hasattr(model, "_match_record"):
            rec_id = model.match_record(rec_dict, parent_dict, model)
        else:
            rec_id = self.match_record(rec_dict, parent_dict, model)
        if not rec_id:
            if not self._spec_import_can_create(model):
                return self._spec_import_forbidden(model, rec_dict)
            vals = self._prepare_import_dict(
                rec_dict, model=model, parent_dict=parent_dict, defaults_model=model
            )
            if self._context.get("dry_run"):
                rec = model.new(vals)
                rec_id = rec.id
                # at this point for NewId records, some fields
                # may need to be set calling the inverse field functions:
                for fname in vals:
                    field = model._fields.get(fname)
                    if isinstance(field.inverse, str):
                        getattr(rec, field.inverse)()
                        rec.write(vals)  # ensure vals values aren't overriden
                    elif (
                        field.inverse
                        and len(inspect.getfullargspec(field.inverse).args) < 2
                    ):
                        field.inverse()
                        rec.write(vals)
            else:
                rec_id = (
                    model.with_context(
                        parent_dict=parent_dict,
                        lang="en_US",
                    )
                    .create(vals)
                    .id
                )
                self._spec_import_record_event(model, "created", rec_id, vals)
        return rec_id
