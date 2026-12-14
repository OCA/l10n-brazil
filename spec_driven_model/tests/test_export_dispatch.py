# Copyright 2026 - TODAY, Raphaël Valyi <raphael.valyi@akretion.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from odoo.tests import TransactionCase, tagged
from odoo_test_helper import FakeModelLoader

from odoo.addons.spec_driven_model.models.spec_export import SpecMixinExport
from odoo.addons.spec_driven_model.tests.purchase_order_lib import Comment


@tagged("post_install", "-at_install")
class TestExportDispatchContract(TransactionCase):
    """The generic export dispatch methods must not be overridden.

    Several electronic document modules (l10n_br_nfe, l10n_br_cte,
    l10n_br_mdfe, l10n_br_nfse_nacional...) stack their own leiaute on the
    SAME models (l10n_br_fiscal.document, res.partner, res.company...), so
    an override of a generic export method in one module also runs for the
    sibling schemas and can silently alter their payloads. Customizations
    belong in the explicit hooks dispatched by the generic methods:

    - _export_m2o_<field_name>       (dispatched by _export_many2one)
    - _export_o2m_<field_name>       (dispatched by _export_one2many)
    - _export_value_<xsd_field>      (dispatched by _export_field)
    - _export_fields_<spec_class>    (dispatched by _export_fields)
    - _export_tag_<schema>_<version>_<tag> (dispatched for tag hooks)

    Overriding one of the dispatch methods listed below fails this test.

    The test runs post_install: the consumer modules are loaded after
    spec_driven_model, so at_install it would only scan the framework
    mixins and never see their models.
    """

    def test_export_dispatch_methods_not_overridden(self):
        protected_methods = (
            "_export_many2one",
            "_export_one2many",
            "_export_field",
            "_export_fields",
            "_export_date",
            "_export_datetime",
            "_export_float_monetary",
            "_export_m2o_generic",
            "_build_binding",
        )
        violations = []
        for model_name in self.env.registry:
            model = self.env[model_name]
            if not isinstance(model, SpecMixinExport):
                continue
            model_class = type(model)
            for method_name in protected_methods:
                method = getattr(model_class, method_name, None)
                if method is not None and method is not getattr(
                    SpecMixinExport, method_name
                ):
                    violations.append(
                        f"{model_name} overrides {method_name} "
                        f"(see {method.__module__})"
                    )
        self.assertEqual(
            violations,
            [],
            "These models override a generic spec_driven_model export "
            "dispatch method, which also runs for the sibling schemas "
            "stacked on the same models and can silently alter their "
            "payloads. Implement an explicit hook instead "
            "(_export_m2o_<field>, _export_o2m_<field>, "
            "_export_value_<xsd_field>, _export_fields_<spec_class>):\n"
            + "\n".join(violations),
        )


class FakePurchaseOrderCase(TransactionCase, FakeModelLoader):
    """Load the fake purchase order the export dispatch tests run on."""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.loader = FakeModelLoader(cls.env, cls.__module__)
        cls.loader.backup_registry()
        cls.addClassCleanup(cls.loader.restore_registry)
        from .test_spec_model import _load_fake_models

        _load_fake_models(cls.loader)
        # TransactionCase.setUpClass took the snapshot of the model attributes
        # that check_attrs compares after every test, before the fake models
        # existed: take it again now that they are loaded.
        default_attrs = cls.attrs_before["base"]
        for model in cls.registry.values():
            cls.attrs_before.setdefault(model._name, set(default_attrs)).update(
                vars(model)
            )

    def _create_po(self):
        return self.env["fake.purchase.order"].create(
            {
                "name": "PO XSD",
                "date_order": "2024-10-08",
                "partner_id": self.env.ref("base.res_partner_1").id,
                "dest_address_id": self.env.ref("base.res_partner_1").id,
            }
        )


class TestExportPruneEmptyGroups(FakePurchaseOrderCase):
    """The pruning of empty stacked groups must cover the xs:choice branches.

    A choice branch declared with xsd_choice_required (e.g. the
    ICMSPrevistoPagtoAntecip branch added to the CTe Timp group by
    NT2026.004) reaches the export with xsd_required=True: exporting an
    empty element for it anyway would make the whole group schema invalid.
    When the schema opts into _export_m2o_prune_empty_groups, such a branch
    must be omitted until one of its denormalized leaves is set.
    """

    def test_choice_required_empty_stacked_group_pruned(self):
        po = self._create_po()
        self.assertTrue(po._poxsd10_stacking_points.get("poxsd10_paymentTerm"))
        self.assertFalse(po.poxsd10_days)

        # the choice branch is required by the schema choice but none of its
        # denormalized leaves is set: it must not be exported at all, an
        # empty element would make the group schema invalid
        po_binding = po._build_binding(spec_schema="poxsd", spec_version="10")
        self.assertIsNone(po_binding.payment_term)

        # once a leaf is set, the branch is exported with its value
        po.poxsd10_days = 30
        po_binding = po._build_binding(spec_schema="poxsd", spec_version="10")
        self.assertEqual(po_binding.payment_term.days, 30)


class TestExportM2oHookWithoutRecord(FakePurchaseOrderCase):
    """A per field _export_m2o_ hook can export a group with no record behind.

    _export_field skips an optional empty many2one that is not a stacking
    point before reaching _export_many2one. The hook must be dispatched
    anyway, like a per tag hook: it owns the decision to leave the tag out
    (False) or to build the group from other data.
    """

    def test_m2o_hook_dispatched_on_an_empty_optional_m2o(self):
        po = self._create_po()
        self.assertFalse(po.poxsd10_comment)
        self.assertNotIn("poxsd10_comment", po._get_stacking_points())
        calls = []

        def hook(record, xsd_required, class_obj):
            calls.append(xsd_required)
            return Comment(value="built by the hook")

        with patch.object(
            type(self.env["fake.purchase.order"]),
            "_export_m2o_poxsd10_comment",
            hook,
            create=True,
        ):
            binding = po._build_binding(spec_schema="poxsd", spec_version="10")
        self.assertEqual(len(calls), 1)
        self.assertEqual(binding.comment, Comment(value="built by the hook"))
