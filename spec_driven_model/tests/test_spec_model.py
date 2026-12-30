# Copyright 2021 Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).
# pylint: disable=reimported

import logging
from unittest.mock import patch

from odoo.api import NewId
from odoo.exceptions import UserError
from odoo.models import MetaModel
from odoo.orm.model_classes import is_model_definition
from odoo.tests import TransactionCase
from odoo.tools.sql import table_exists

from .fake_registry import FakePackage, FakeRegistryLoader

_logger = logging.getLogger(__name__)


def _load_fake_models(loader):
    # import a simpilified equivalent of purchase module
    # a downstream _inherit extension of the remaining model poxsd.10.comment
    # (mirrors l10n_br_account_nfe extending nfe.40.detpag, see issue #4668)
    from .fake_comment_extension import CommentExtension
    from .fake_mixin import PoXsdMixin
    from .fake_odoo_purchase import (
        PurchaseOrder as FakePurchaseOrder,
    )
    from .fake_odoo_purchase import (
        PurchaseOrderLine as FakePurchaseOrderLine,
    )
    from .spec_poxsd import (
        Comment,
        Item,
        Items,
        PaymentTerm,
        PurchaseOrderType,
        Usaddress,
    )
    from .spec_purchase import (
        PurchaseOrder as SpecPurchaseOrder,
    )
    from .spec_purchase import (
        PurchaseOrderLine as SpecPurchaseOrderLine,
    )
    from .spec_purchase import (
        ResPartner,
    )

    loader.update_registry(
        (
            PoXsdMixin,
            Items,
            Item,
            Usaddress,
            PaymentTerm,
            Comment,
            CommentExtension,
            PurchaseOrderType,
            PaymentTerm,
            ResPartner,
            FakePurchaseOrder,
            FakePurchaseOrderLine,
            SpecPurchaseOrder,
            SpecPurchaseOrderLine,
        )
    )

    # import generated spec mixins
    from .fake_mixin import PoXsdMixin
    from .spec_poxsd import Item, Items, PaymentTerm, PurchaseOrderType, Usaddress

    loader.update_registry(
        (PoXsdMixin, Item, Items, Usaddress, PaymentTerm, PurchaseOrderType)
    )

    # inject the mixins into existing Odoo models
    from .spec_purchase import (
        PurchaseOrder as PurchaseOrder2,
    )
    from .spec_purchase import (
        PurchaseOrderLine,
        ResPartner,
    )

    loader.update_registry((ResPartner, PurchaseOrderLine, PurchaseOrder2))
    # the binding lib should be loaded in sys.modules:
    from . import purchase_order_lib  # NOQA


class TestSpecModel(TransactionCase):
    """
    A simple usage example using the reference PurchaseOrderSchema.xsd
    https://docs.microsoft.com/en-us/visualstudio/xml-tools/sample-xsd-file-purchase-order-schema?view=vs-2019
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # The remaining schema models import access rights for these groups.
        # Real consumers provide them in their own security data.
        for name, label in (
            ("group_user", "Spec Test User"),
            ("group_manager", "Spec Test Manager"),
        ):
            group = cls.env["res.groups"].create({"name": label})
            cls.env["ir.model.data"].create(
                {
                    "module": "spec_driven_model",
                    "name": name,
                    "model": "res.groups",
                    "res_id": group.id,
                }
            )
        cls.loader = FakeRegistryLoader(cls.env, "spec_driven_model")
        cls.loader.backup_registry()
        cls.addClassCleanup(cls.loader.restore_registry)
        _load_fake_models(cls.loader)

    def test_spec_models(self):
        self.assertTrue(
            set(self.env["res.partner"]._fields.keys()).issuperset(
                set(self.env["poxsd.10.usaddress"]._fields.keys())
            )
        )

        self.assertTrue(
            set(self.env["fake.purchase.order.line"]._fields.keys()).issuperset(
                set(self.env["poxsd.10.item"]._fields.keys())
            )
        )

    def test_fix_camel_case(self):
        partner = self.env["res.partner"]
        self.assertEqual(partner.fix_camel_case(""), "")
        self.assertEqual(partner.fix_camel_case("PedRegEvento"), "PedRegEvento")
        self.assertEqual(partner.fix_camel_case("TcinfDPS"), "TcinfDps")

    def test_stacked_model(self):
        po_fields_or_stacking = set(self.env["fake.purchase.order"]._fields.keys())
        po_fields_or_stacking.update(
            set(self.env["fake.purchase.order"]._poxsd10_stacking_points.keys())
        )
        self.assertTrue(
            po_fields_or_stacking.issuperset(
                set(self.env["poxsd.10.purchaseordertype"]._fields.keys())
            )
        )
        self.assertEqual(
            list(self.env["fake.purchase.order"]._poxsd10_stacking_points.keys()),
            ["poxsd10_paymentTerm", "poxsd10_items"],
        )

        # let's ensure fields are remapped to their proper concrete types:
        self.assertEqual(
            self.env["fake.purchase.order"]._fields["poxsd10_shipTo"].comodel_name,
            "res.partner",
        )
        self.assertEqual(
            self.env["fake.purchase.order"]._fields["poxsd10_billTo"].comodel_name,
            "res.partner",
        )

        self.assertEqual(
            self.env["fake.purchase.order"]._fields["poxsd10_item"].comodel_name,
            "fake.purchase.order.line",
        )

    def test_create_export_import(self):
        # a partner of our own (no demo data), with a name no demo partner has,
        # so that the import below can only match this one
        partner = self.env["res.partner"].create(
            {
                "name": "Wood Corner Spec",
                "street": "1839 Arbor Way",
                "city": "Turlock",
                "state_id": self.env.ref("base.state_us_5").id,
                "country_id": self.env.ref("base.us").id,
            }
        )
        # 1st we create an Odoo PO:
        po = self.env["fake.purchase.order"].create(
            {
                "name": "PO XSD",
                "date_order": "2024-10-08",
                "partner_id": partner.id,
                "dest_address_id": partner.id,
            }
        )
        self.env["fake.purchase.order.line"].create(
            {
                "name": "Some product desc",
                "product_qty": 42,
                "price_unit": 13,
                "order_id": po.id,
            }
        )

        # 2nd we serialize it into a binding object:
        # (that could be further XML serialized)
        po_binding = po._build_binding(spec_schema="poxsd", spec_version="10")
        self.assertEqual(
            [s.__name__ for s in type(po_binding).mro()],
            ["PurchaseOrderType", "object"],
        )
        self.assertEqual(po_binding.bill_to.name, "Wood Corner Spec")
        self.assertEqual(po_binding.items.item[0].product_name, "Some product desc")
        self.assertEqual(po_binding.items.item[0].quantity, 42)
        self.assertEqual(po_binding.items.item[0].usprice, "13")  # FIXME

        # 3rd we serialize po_binding as XML and check the output:
        try:
            from xsdata.formats.dataclass.serializers import XmlSerializer
            from xsdata.formats.dataclass.serializers.config import SerializerConfig

            serializer = XmlSerializer(config=SerializerConfig(indent="  "))
            xml = serializer.render(obj=po_binding, ns_map=None)
            expected_xml = """<?xml version="1.0" encoding="UTF-8"?>
<PurchaseOrderType orderDate="2024-10-08">
  <ns0:shipTo xmlns:ns0="http://tempuri.org/PurchaseOrderSchema.xsd" country="US">
    <ns0:name>Wood Corner Spec</ns0:name>
    <ns0:street>1839 Arbor Way</ns0:street>
    <ns0:city>Turlock</ns0:city>
    <ns0:state>California</ns0:state>
    <ns0:zip>0</ns0:zip>
  </ns0:shipTo>
  <ns0:billTo xmlns:ns0="http://tempuri.org/PurchaseOrderSchema.xsd" country="US">
    <ns0:name>Wood Corner Spec</ns0:name>
    <ns0:street>1839 Arbor Way</ns0:street>
    <ns0:city>Turlock</ns0:city>
    <ns0:state>California</ns0:state>
    <ns0:zip>0</ns0:zip>
  </ns0:billTo>
  <ns0:items xmlns:ns0="http://tempuri.org/PurchaseOrderSchema.xsd">
    <ns0:item>
      <ns0:productName>Some product desc</ns0:productName>
      <ns0:quantity>42</ns0:quantity>
      <ns0:USPrice>13</ns0:USPrice>
    </ns0:item>
  </ns0:items>
</PurchaseOrderType>
"""
            self.assertEqual(xml, expected_xml)

        except ImportError:
            _logger.error("xsdata Python lib not installed, skipping XML test!")

        # 4th we import an Odoo PO from this binding object
        # first we will do a dry run import:
        imported_po_dry_run = self.env["fake.purchase.order"].build_from_binding(
            "poxsd", "10", po_binding, dry_run=True
        )
        assert isinstance(imported_po_dry_run.id, NewId)

        # now a real import:
        imported_po = self.env["fake.purchase.order"].build_from_binding(
            "poxsd", "10", po_binding
        )
        self.assertEqual(imported_po.partner_id.name, "Wood Corner Spec")
        self.assertEqual(imported_po.partner_id.id, partner.id)
        self.assertEqual(imported_po.order_line[0].name, "Some product desc")

    def _export_po_line_name(self, line_name):
        """Export a purchase order with a single line named line_name and
        return the productName of its binding."""
        # a partner of our own: the 19.0 CI installs without demo data
        partner = self.env["res.partner"].create(
            {
                "name": "Wood Corner Spec",
                "street": "1839 Arbor Way",
                "city": "Turlock",
                "state_id": self.env.ref("base.state_us_5").id,
                "country_id": self.env.ref("base.us").id,
            }
        )
        po = self.env["fake.purchase.order"].create(
            {
                "name": "PO XSD",
                "date_order": "2024-10-08",
                "partner_id": partner.id,
                "dest_address_id": partner.id,
            }
        )
        self.env["fake.purchase.order.line"].create(
            {
                "name": line_name,
                "product_qty": 1,
                "price_unit": 13,
                "order_id": po.id,
            }
        )
        po_binding = po._build_binding(spec_schema="poxsd", spec_version="10")
        return po, po_binding.items.item[0].product_name

    def test_export_cuts_values_longer_than_the_xsd_max_length(self):
        """
        A string longer than the maxLength of its schema field is cut on
        export, the Odoo record keeping the full value.

        The maxLength is read from the binding metadata, which xsdata fills
        from the XSD restriction, so the schema is the single source of
        truth and no Odoo module hard codes the size of each tag.
        """
        line_name = "Some product description way too long for the schema"
        po, product_name = self._export_po_line_name(line_name)
        self.assertEqual(product_name, "Some product descrip")
        self.assertEqual(len(product_name), 20)
        # the Odoo record is left untouched:
        self.assertEqual(po.order_line.name, line_name)

        # a value under the limit is exported as is:
        _, product_name = self._export_po_line_name("Some product desc")
        self.assertEqual(product_name, "Some product desc")

        # a cut must not leave the trailing space the XSD patterns forbid:
        _, product_name = self._export_po_line_name("1234567890123456789 a")
        self.assertEqual(product_name, "1234567890123456789")

    def _make_binding_with_new_partner(self, partner_name):
        """Build a poxsd binding where billTo/shipTo use a brand new partner."""
        from .purchase_order_lib import (
            Items,
            PurchaseOrderType,
            Usaddress,
        )

        # Only set the name field to avoid recursively trying to create
        # res.country.state/res.city records (which require country_id etc.)
        new_address = Usaddress(name=partner_name)
        return PurchaseOrderType(
            ship_to=new_address,
            bill_to=new_address,
            items=Items(item=[]),
        )

    def test_import_blacklist_prevents_create(self):
        """Blacklisting res.partner prevents creating it during import."""
        binding = self._make_binding_with_new_partner("Brand New Partner X")

        partner_before = self.env["res.partner"].search_count(
            [("name", "=", "Brand New Partner X")]
        )
        self.assertEqual(partner_before, 0)

        # dry_run=True so the fake.purchase.order isn't persisted
        # (partner_id is required but we intentionally leave it unset)
        imported_po = (
            self.env["fake.purchase.order"]
            .with_context(
                spec_create_forbidden_models=["res.partner"],
            )
            .build_from_binding("poxsd", "10", binding, dry_run=True)
        )

        # partner was NOT created
        partner_after = self.env["res.partner"].search_count(
            [("name", "=", "Brand New Partner X")]
        )
        self.assertEqual(partner_after, 0)
        # the m2o is left empty (False)
        self.assertFalse(imported_po.partner_id)

    def test_import_blacklist_allows_existing_match(self):
        """Blacklisting still allows matching an existing record."""
        existing = self.env["res.partner"].create(
            {"name": "Existing Match Partner", "street": "Existing St"}
        )

        binding = self._make_binding_with_new_partner("Existing Match Partner")

        imported_po = (
            self.env["fake.purchase.order"]
            .with_context(
                spec_create_forbidden_models=["res.partner"],
            )
            .build_from_binding("poxsd", "10", binding)
        )

        # the existing partner was matched, not created
        self.assertEqual(imported_po.partner_id, existing)

    def test_import_whitelist_restricts_create(self):
        """Whitelisting only allows creating the listed models."""
        binding = self._make_binding_with_new_partner("Whitelist Test Partner")

        # dry_run=True so the PO isn't persisted without its required partner
        imported_po = (
            self.env["fake.purchase.order"]
            .with_context(
                spec_create_allowed_models=["fake.purchase.order.line"],
            )
            .build_from_binding("poxsd", "10", binding, dry_run=True)
        )

        # res.partner is NOT in the whitelist -> creation forbidden
        self.assertFalse(imported_po.partner_id)
        partner_count = self.env["res.partner"].search_count(
            [("name", "=", "Whitelist Test Partner")]
        )
        self.assertEqual(partner_count, 0)

    def test_import_forbidden_action_raise(self):
        """spec_create_forbidden_action='raise' triggers a UserError.

        The error message must be clear about what model was searched and with
        which keys/domain so the user can create/map the record manually.
        """
        binding = self._make_binding_with_new_partner("Raise Test Partner")

        with self.assertRaises(UserError) as ctx:
            self.env["fake.purchase.order"].with_context(
                spec_create_forbidden_models=["res.partner"],
                spec_create_forbidden_action="raise",
            ).build_from_binding("poxsd", "10", binding, dry_run=True)

        message = str(ctx.exception)
        # the model is mentioned (res.partner description)
        self.assertIn("Contact", message)
        # the search keys/domain used are described
        self.assertIn("Searched using:", message)
        # the XML values that failed to match are echoed
        self.assertIn("Raise Test Partner", message)

    def test_import_default_allows_create(self):
        """Without any policy context, creation still works (backward compat)."""
        binding = self._make_binding_with_new_partner("Default Create Partner")

        imported_po = self.env["fake.purchase.order"].build_from_binding(
            "poxsd", "10", binding
        )

        # partner WAS created (no policy set = historical behaviour)
        self.assertTrue(imported_po.partner_id)
        self.assertEqual(imported_po.partner_id.name, "Default Create Partner")

    def test_polymorphic_comodel_from_binding_type(self):
        binding_type = "Cte.Tcte.Ide"
        expected_model_name = "cte.40.ide"
        # in the l10n_br_cte module tcte_ide is actually expected
        # but expecting the last combo here allows us to check the iterations/combos
        available_models = {expected_model_name: "Found Fallback Model"}

        method_path = (
            "odoo.addons.spec_driven_model.models.spec_mixin."
            "SpecMixin._get_concrete_model"
        )
        with patch(method_path) as mock_get_concrete_model:
            mock_get_concrete_model.side_effect = lambda name: available_models.get(
                name
            )
            model_instance = self.env["spec.mixin"].with_context(
                spec_schema="cte", spec_version="40"
            )
            result = model_instance._comodel_from_binding_type(binding_type)

        assert result == "Found Fallback Model"

        # Check the full sequence of calls.
        actual_calls = [c.args[0] for c in mock_get_concrete_model.call_args_list]
        expected_model_suffixes = [
            "cte.40.cte_ide",
            "cte.40.cte_tcte_ide",
            "cte.40.ide",  # This is the one that should be found (in this test)
        ]

        assert actual_calls == expected_model_suffixes
        assert mock_get_concrete_model.call_count == len(expected_model_suffixes)

    def test_spec_prefix_without_schema_answers_a_single_value(self):
        """`_spec_prefix()` answers one value when asked for one."""
        model = self.env["spec.mixin"].with_context(
            spec_schema=False, spec_version=False
        )
        self.assertIsNone(model._spec_prefix())
        self.assertEqual(model._spec_prefix(split=True), (None, None))

    def test_model_without_odoo_module_does_not_break_the_registry(self):
        """A prefix that resolves without a spec module must not abort the load."""
        model = self.env["spec.mixin"].with_context(
            spec_schema="nosuch", spec_version="10"
        )
        self.assertEqual(model._spec_prefix(), "nosuch10")
        self.assertIsNone(model._get_spec_property("odoo_module"))
        self.assertIsNone(model._register_remaining_schema_models_hook())
        self.assertFalse(
            hasattr(self.env.registry, "_nosuch_register_hook_loaded"),
            "the model with no spec module consumed the load key of the schema",
        )

    def test_reflection_needed_signals(self):
        """hook v2 guard: _spec_reflection_needed picks the full (writing) path
        exactly when it must -- while a module is installing/updating, and (the
        essential safety net) whenever a concrete remaining model is not yet
        backed by its SQL table -- and only then. This is what keeps
        install/update (and the pre-STEP-9 post_init_hook load, where a CT-e
        import builds cte.40.infoutros before its table exists) on the full path
        while letting the ordinary boot skip it.
        """
        registry = self.env.registry
        hook_model = self.env["spec.mixin.poxsd"]
        # a table that certainly exists, and one that certainly does not
        existing_table = self.env["ir.model"]._table  # "ir_model"
        missing_table = "poxsd_10_does_not_exist"

        saved_updated_modules = registry.updated_modules
        try:
            # a module install/update in progress always forces the full path,
            # even when every concrete table is already present
            registry.updated_modules = ["spec_driven_model"]
            self.assertTrue(
                hook_model._spec_reflection_needed([existing_table]),
                "an install/update in progress must take the full reflection path",
            )

            # ordinary load with a concrete table still missing -> full path. This is
            # the CI #4718 case: l10n_br_cte's post_init_hook runs the hook before
            # STEP 9, and reflecting is mandatory or the import INSERT fails
            registry.updated_modules = []
            self.assertTrue(
                hook_model._spec_reflection_needed([existing_table, missing_table]),
                "a concrete remaining model without its SQL table must fall "
                "back to the full reflection path",
            )

            # ordinary load with every concrete table present -> read-only
            self.assertFalse(
                hook_model._spec_reflection_needed([existing_table]),
                "with every concrete table present the load must be read-only",
            )

            # ordinary load with no concrete tables at all -> nothing to reflect
            self.assertFalse(
                hook_model._spec_reflection_needed([]),
                "with no concrete remaining models there is nothing to reflect",
            )
        finally:
            registry.updated_modules = saved_updated_modules

    def test_the_access_guard_matches_a_declared_access(self):
        mixin = type(self.env["spec.mixin"])

        access_data = []
        mixin._auto_fill_access_data(self.env, "spec_driven_model", access_data)
        self.assertEqual(
            [row[0] for row in access_data],
            ["access_spec_mixin_user", "access_spec_mixin_manager"],
        )

        self.env["ir.access"].create(
            {
                "name": "access_spec_mixin_user",
                "model_id": self.env["ir.model"]._get("spec.mixin").id,
                "group_id": self.env.ref("base.group_user").id,
                "operation": "r",
            }
        )

        access_data = []
        mixin._auto_fill_access_data(self.env, "spec_driven_model", access_data)
        self.assertEqual([row[0] for row in access_data], ["access_spec_mixin_manager"])

    def test_access_group_falls_back_to_a_dependency(self):
        mixin = type(self.env["spec.mixin"])
        # setUpClass provides module-level groups for the ACL imports of the
        # other tests; this one exercises the fallback, so remove them first.
        data = self.env["ir.model.data"].search(
            [
                ("module", "=", "spec_driven_model"),
                ("name", "in", ("group_user", "group_manager")),
            ]
        )
        groups = self.env["res.groups"].browse(data.mapped("res_id"))
        data.unlink()
        groups.unlink()
        # spec_driven_model has no group: base, its dependency, has group_user
        self.assertEqual(
            mixin._spec_access_group(self.env, "spec_driven_model", "user"),
            "base.group_user",
        )
        # no module in the chain has group_manager
        self.assertEqual(
            mixin._spec_access_group(self.env, "spec_driven_model", "manager"),
            "base.group_system",
        )
        access_data = []
        mixin._auto_fill_access_data(self.env, "spec_driven_model", access_data)
        for row in access_data:
            self.assertTrue(self.env.ref(row[3], raise_if_not_found=False), row)


class TestSpecModelRegistryReload(TransactionCase):
    """
    Tests that rebuild the registry themselves: they get the fake models
    loaded again for each test, so that no test sees the registry another
    one rebuilt.
    """

    def setUp(self):
        super().setUp()
        self.loader = FakeRegistryLoader(self.env, "spec_driven_model")
        self.loader.backup_registry()
        _load_fake_models(self.loader)
        self.addCleanup(self.loader.restore_registry)

    def test_remaining_model_cleanup_survives_an_exception(self):
        """The module_to_models cleanup must run even when the hook raises.

        The cleanup that fixes #4668 sits at the end of
        _register_remaining_schema_models_hook, after init_models. Any exception
        raised in that window -- init_models recomputing a field that a
        downstream module broke, for instance -- used to skip the cleanup and
        leave the synthesized concrete class in MetaModel.module_to_models. From
        then on every registry build in the process fed that class back as a
        base of (SpecModel, ...) and died with an inconsistent MRO, so a single
        transient error turned into a server that could not rebuild its registry
        until the process was restarted.
        """
        from unittest import mock

        from odoo.modules.registry import Registry

        from ..models.spec_models import SpecModel
        from .fake_mixin import PoXsdMixin
        from .spec_poxsd import Comment

        registry = self.env.registry
        cr = self.env.cr
        module_to_models = MetaModel._module_to_models__

        def concrete_classes_left():
            return [
                cls
                for cls in module_to_models["spec_driven_model"]
                if is_model_definition(cls)
                and issubclass(cls, SpecModel)
                and cls._name == "poxsd.10.comment"
            ]

        original_init_models = Registry.init_models

        def failing_init_models(self, cr, model_names, context, install=True):
            if any(name.startswith("poxsd.10.") for name in model_names):
                raise AttributeError("simulated failure inside the hook window")
            return original_init_models(self, cr, model_names, context, install)

        ready = registry.ready
        saved_module_classes = list(module_to_models["spec_driven_model"])
        try:
            registry.__dict__.pop("_poxsd_register_hook_loaded", None)
            self.loader.update_registry((PoXsdMixin, Comment))
            registry.ready = True
            with mock.patch.object(Registry, "init_models", failing_init_models):
                # not assertRaises: on Odoo 20 its savepoint wrapper re-runs
                # the registry hooks when it restores the ORM state, and the
                # still mocked init_models would raise again inside the
                # savepoint release, leaking the transaction state
                try:
                    registry._setup_models__(cr)
                except AttributeError as exc:
                    self.assertIn("simulated failure", str(exc))
                else:
                    self.fail("the hook did not raise")

            self.assertEqual(
                concrete_classes_left(),
                [],
                "the hook leaked a concrete class after raising; the next "
                "registry build would crash with an inconsistent MRO (#4668)",
            )
            self.assertFalse(
                hasattr(registry, "_poxsd_register_hook_loaded"),
                "the hook kept its load key after raising; a later call would "
                "return early instead of building and reflecting again",
            )
        finally:
            module_to_models["spec_driven_model"] = saved_module_classes
            registry.ready = ready
            registry.__dict__.pop("_poxsd_register_hook_loaded", None)

    def test_registry_reload_with_extended_remaining_model(self):
        """Regression test for issue #4668.

        _register_remaining_schema_models_hook turns *remaining* spec models
        (those not injected into a concrete Odoo model, e.g. poxsd.10.comment
        or nfe.40.detpag) into concrete models by building a class
        ``type(name, (SpecModel, *definition_bases))``. A real server rebuilds
        the whole registry (``Registry.new``) on every module install/update.
        If that concrete class lingers in ``MetaModel.module_to_models``, that
        rebuild re-consumes it as a stale base of the model; being a subclass of
        the very classes that extend the model via ``_inherit`` (here
        CommentExtension, like l10n_br_account_nfe for nfe.40.detpag), Odoo
        accumulates it after the extension and ``setup_models`` crashes with
        "Cannot create a consistent method resolution order".
        """
        from unittest import mock

        from ..models.spec_models import SpecModel
        from .fake_comment_extension import CommentExtension
        from .fake_mixin import PoXsdMixin
        from .spec_poxsd import Comment

        registry = self.env.registry
        cr = self.env.cr
        module_to_models = MetaModel._module_to_models__

        def concrete_classes_left():
            # the concrete class the hook builds for poxsd.10.comment is a
            # SpecModel subclass named after the model (the genuine definition
            # classes -- Comment, CommentExtension -- are plain AbstractModels)
            return [
                cls
                for cls in module_to_models["spec_driven_model"]
                if is_model_definition(cls)
                and issubclass(cls, SpecModel)
                and cls._name == "poxsd.10.comment"
            ]

        def clear_hook_guard():
            # a fresh Registry.new() has no per-schema guard, so the hook runs
            registry.__dict__.pop("_poxsd_register_hook_loaded", None)

        ready = registry.ready
        saved_module_classes = list(module_to_models["spec_driven_model"])
        try:
            # build #1: rebuild the remaining model and its downstream _inherit
            # extension as abstract mixins, then run setup_models() so the hook
            # builds the concrete poxsd.10.comment (setup_models only runs
            # the registry hooks when the registry is ready, as after a real
            # module load). On a real server this concrete class stays
            # registered in module_to_models across registry rebuilds; the fix
            # must not leave it there.
            clear_hook_guard()
            self.loader.update_registry((PoXsdMixin, Comment, CommentExtension))
            registry.ready = True
            registry._setup_models__(cr)

            self.assertEqual(
                concrete_classes_left(),
                [],
                "the hook left a concrete class in module_to_models; "
                "the next Registry.new() would rebuild it as a stale base and "
                "crash with an inconsistent MRO (#4668)",
            )

            # build #2: mimic the next Registry.new() -- re-consume
            # module_to_models and re-run setup_models() without scrubbing it
            # first (as a real server does). Were a stale concrete class
            # present, Odoo would rebuild it as a base of poxsd.10.comment and
            # raise "Cannot create a consistent method resolution order".
            clear_hook_guard()
            with mock.patch.object(cr, "commit"):
                # a registry is loaded while not ready, then its hooks run
                registry.ready = False
                registry.load(FakePackage("spec_driven_model"))
                registry.ready = True
                registry._setup_models__(cr)
        finally:
            module_to_models["spec_driven_model"] = saved_module_classes
            registry.ready = ready

    def test_hook_reflects_again_when_the_tables_are_gone(self):
        """A reflection done inside a transaction rolled back afterwards (an
        at_install test importing a document, before Odoo calls _register_hook
        once all the modules are loaded) leaves the hook guard on the registry
        and no table. The next call must create the tables again, without
        building the classes a second time (#4668)."""
        registry = self.env.registry
        cr = self.env.cr
        mixin = self.env["spec.mixin.poxsd"]
        registry.__dict__.pop("_poxsd_register_hook_loaded", None)
        try:
            # not assertRaises: on Odoo 20 its wrapper rolls the savepoint
            # back through _FlushingSavepoint.restore_state(), which runs the
            # registry hooks again and heals the table before we can check it
            try:
                with cr.savepoint(flush=False):
                    mixin._register_hook()  # reflects inside the savepoint
                    self.assertTrue(table_exists(cr, "poxsd_10_comment"))
                    model_class = registry["poxsd.10.comment"]
                    raise RuntimeError("roll the reflection back")
            except RuntimeError as exc:
                self.assertIn("roll the reflection back", str(exc))
            self.assertFalse(table_exists(cr, "poxsd_10_comment"))

            mixin._register_hook()  # what Odoo does once the modules are loaded
            self.assertTrue(table_exists(cr, "poxsd_10_comment"))
            self.assertIs(
                registry["poxsd.10.comment"],
                model_class,
                "the hook built the remaining model class a second time (#4668)",
            )
        finally:
            registry.__dict__.pop("_poxsd_register_hook_loaded", None)

    def test_check_tables_exist_recreates_the_remaining_tables(self):
        """After that rollback, init_models() of the next module runs
        Registry.check_tables_exist() before the hook runs again. SpecModel.init()
        must recreate the remaining tables with their foreign keys (no "has no
        table" error) and have the hook reflect the models again."""
        registry = self.env.registry
        cr = self.env.cr
        mixin = self.env["spec.mixin.poxsd"]
        fk_query = """SELECT conname FROM pg_constraint
                      WHERE contype = 'f' AND conrelid = 'poxsd_10_comment'::regclass"""
        registry.__dict__.pop("_poxsd_register_hook_loaded", None)
        try:
            mixin._register_hook()
            cr.execute(fk_query)
            foreign_keys = {row[0] for row in cr.fetchall()}

            # what the rollback of that transaction leaves behind
            cr.execute("DROP TABLE poxsd_10_comment CASCADE")
            with self.assertNoLogs("odoo.registry", "ERROR"):
                registry.init_models(cr, ["res.country"], {})
            self.assertTrue(table_exists(cr, "poxsd_10_comment"))
            cr.execute(fk_query)
            self.assertEqual({row[0] for row in cr.fetchall()}, foreign_keys)
            loaded = registry._poxsd_register_hook_loaded
            self.assertTrue(loaded["reflect_again"])

            mixin._register_hook()
            self.assertFalse(loaded["reflect_again"])
        finally:
            registry.__dict__.pop("_poxsd_register_hook_loaded", None)

    def _clear_poxsd_hook_guard(self):
        # a fresh Registry.new() has no per-schema guard, so the hook runs;
        # here we clear it to run the hook again inside a single test process
        self.env.registry.__dict__.pop("_poxsd_register_hook_loaded", None)

    def test_hook_read_only_on_ordinary_registry_load(self):
        """hook v2: an ordinary registry load performs zero reflection writes.

        _register_remaining_schema_models_hook runs on every registry load
        (every ``Registry.new``). It must always rebuild the Python classes of
        the *remaining* spec models (poxsd.10.comment here, nfe.40.detpag/det/...
        in l10n_br_nfe) in memory, but reflecting them into the database (via
        ``registry.init_models``, plus ir.access and the ir.model.data
        magic-field create/unlink cycle) only has to happen on install/update.
        Once the models are reflected, a subsequent ordinary load (server boot,
        a fresh worker's own registry, a second ``Registry.new`` for another
        database on a dbfilter instance) must be read-only: it must NOT call
        ``init_models`` for the remaining models again -- that is the write
        churn concurrent workers race on (duplicate key / serialization /
        deadlock on ir_model_data). This is the write-churn sibling of the
        class-leak fixes #4664/#4670 and the successor of #3809.

        The hook cannot be invoked twice by hand on a live registry (the second
        build would consume the concrete class the first one left among the
        model bases and crash with an inconsistent MRO -- exactly #4668), so we
        drive it through real registry rebuilds like
        ``test_registry_reload_with_extended_remaining_model`` does, and spy on
        ``registry.init_models`` to see whether the hook reflected the remaining
        models on each rebuild.
        """
        from unittest import mock

        from .fake_comment_extension import CommentExtension
        from .fake_mixin import PoXsdMixin
        from .spec_poxsd import Comment

        registry = self.env.registry
        cr = self.env.cr

        real_init_models = registry.init_models
        # setup_models() never calls init_models(); within a registry rebuild
        # the only caller reflecting poxsd.10.comment is our hook, so this spy
        # captures exactly the hook's reflection.
        reflected = []

        def spy_init_models(cr_, model_names, context, install=True):
            if "poxsd.10.comment" in set(model_names):
                reflected.append(list(model_names))
            return real_init_models(cr_, model_names, context, install)

        ready = registry.ready
        saved_updated_modules = registry.updated_modules
        saved_module_classes = list(MetaModel._module_to_models__["spec_driven_model"])
        try:
            # rebuild #1 -- install/update in progress: the hook must reflect the
            # remaining model, whatever how the test db was built
            registry.updated_modules = ["spec_driven_model"]
            self._clear_poxsd_hook_guard()
            self.loader.update_registry((PoXsdMixin, Comment, CommentExtension))
            registry.ready = True
            with mock.patch.object(
                registry, "init_models", side_effect=spy_init_models
            ):
                registry._setup_models__(cr)
            self.assertTrue(
                reflected,
                "sanity: on an install/update the hook must reflect the "
                "remaining models (else the read-only assertion below is void)",
            )

            # rebuild #2 -- an ordinary registry load (nothing installed or
            # updated): the hook must NOT reflect the remaining models again.
            reflected.clear()
            registry.updated_modules = []
            self._clear_poxsd_hook_guard()
            with (
                mock.patch.object(registry, "init_models", side_effect=spy_init_models),
                mock.patch.object(cr, "commit"),
            ):
                # a registry is loaded while not ready, then its hooks run
                registry.ready = False
                registry.load(FakePackage("spec_driven_model"))
                registry.ready = True
                registry._setup_models__(cr)
            self.assertEqual(
                reflected,
                [],
                "an ordinary registry load re-reflected the remaining spec "
                "models (called init_models); it must be read-only once they "
                "are reflected, or concurrent workers race the same "
                "ir_model_data writes on a dbfilter instance",
            )
        finally:
            MetaModel._module_to_models__["spec_driven_model"] = saved_module_classes
            registry.updated_modules = saved_updated_modules
            registry.ready = ready
            self._clear_poxsd_hook_guard()

    def test_register_hook_runs_for_every_stacked_schema(self):
        """The hook also runs for the schemas the MRO does not resolve to."""
        from ..models.spec_mixin import SpecMixin
        from .fake_other_schema.fake_purchase_order import PurchaseOrder

        self.loader.update_registry((PurchaseOrder,))
        order = self.env["fake.purchase.order"]
        self.assertEqual(order._spec_prefix(), "otherxsd10")

        prefixes = []
        with patch.object(
            SpecMixin,
            "_register_remaining_schema_models_hook",
            autospec=True,
            side_effect=lambda rec: prefixes.append(rec._spec_prefix()),
        ):
            order._register_hook()
            self.assertEqual(prefixes, ["otherxsd10", "poxsd10"])

            prefixes.clear()
            order.with_context(spec_schema="poxsd", spec_version="10")._register_hook()
            self.assertEqual(prefixes, ["poxsd10"])

    def test_hook_recreates_the_access_rules_alone(self):
        """The access rules can be rolled back while the tables come back:
        Registry.check_tables_exist() recreates the tables of a rolled back
        reflection (SpecModel.init) without its ir.access rows. The hook
        must restore the rules, or the remaining models stay unreachable for
        every user but the superuser."""
        registry = self.env.registry
        mixin = self.env["spec.mixin.poxsd"]
        model = self.env["ir.model"]._get("poxsd.10.comment")
        Access = self.env["ir.access"]
        registry.__dict__.pop("_poxsd_register_hook_loaded", None)
        try:
            mixin._register_hook()
            access = Access.search([("model_id", "=", model.id)])
            self.assertTrue(access, "sanity: the reflection created access rules")
            names = sorted(access.mapped("name"))
            access.unlink()

            # the next module's init_models() recreated the tables and cleared
            # the reflect_again flag of the guard: only the rules are missing
            registry._poxsd_register_hook_loaded["reflect_again"] = False

            mixin._register_hook()
            self.assertEqual(
                sorted(Access.search([("model_id", "=", model.id)]).mapped("name")),
                names,
                "the hook left the remaining models without access rules",
            )
        finally:
            registry.__dict__.pop("_poxsd_register_hook_loaded", None)

    def test_hook_restores_access_despite_a_restriction_without_group(self):
        """A global ir.access row is a record rule, not a permission.

        In Odoo 20 ir.access holds both the access permissions (rows with a
        group) and the record rules (rows without a group). A leftover
        restriction must not be taken for an access grant, or the hook
        believes the remaining model still has access and leaves it
        unreachable for every user but the superuser.
        """
        registry = self.env.registry
        mixin = self.env["spec.mixin.poxsd"]
        model = self.env["ir.model"]._get("poxsd.10.comment")
        Access = self.env["ir.access"]
        registry.__dict__.pop("_poxsd_register_hook_loaded", None)
        try:
            mixin._register_hook()
            Access.search([("model_id", "=", model.id)]).unlink()
            # what a rollback can leave behind: only a global restriction
            Access.create(
                {
                    "name": "poxsd.10.comment global restriction",
                    "model_id": model.id,
                    "operation": "r",
                    "domain": "[('id', '=', 0)]",
                }
            )
            self.assertEqual(
                mixin._spec_models_without_access(["poxsd.10.comment"]),
                {"poxsd.10.comment"},
                "a restriction without a group was taken for an access grant",
            )

            registry._poxsd_register_hook_loaded["reflect_again"] = False
            mixin._register_hook()
            self.assertTrue(
                Access.search([("model_id", "=", model.id), ("group_id", "!=", False)]),
                "the hook left the remaining model without access permissions",
            )
        finally:
            registry.__dict__.pop("_poxsd_register_hook_loaded", None)

    def test_remaining_model_create_write(self):
        """The dynamically built remaining model needs _fields_update_order__.

        Registry._setup_models__ fills it after _setup_fields(); without the
        same map on the concretely built model, create()/write() fail with a
        KeyError on the field.
        """
        registry = self.env.registry
        registry.__dict__.pop("_poxsd_register_hook_loaded", None)
        try:
            self.env["spec.mixin.poxsd"]._register_hook()
            comment = self.env["poxsd.10.comment"].create({"poxsd10_extra": "x"})
            comment.write({"poxsd10_extra": "y"})
            self.assertEqual(comment.poxsd10_extra, "y")
        finally:
            registry.__dict__.pop("_poxsd_register_hook_loaded", None)
