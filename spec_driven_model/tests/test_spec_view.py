# Copyright 2026 Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).

from lxml import etree

from odoo_test_helper import FakeModelLoader

from odoo.tests import TransactionCase


class TestSpecView(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.loader = FakeModelLoader(cls.env, cls.__module__)
        cls.loader.backup_registry()
        cls.addClassCleanup(cls.loader.restore_registry)
        from .spec_view_fixture import (
            Child,
            Gated,
            Root,
            SpecViewDoc,
            SpecViewMixin,
        )

        cls.loader.update_registry(
            (SpecViewMixin, Root, Child, Gated, SpecViewDoc)
        )
        # TransactionCase.setUpClass took the snapshot of the model attributes
        # before the fake models existed: take it again now that they are loaded.
        default_attrs = cls.attrs_before["base"]
        for model in cls.registry.values():
            cls.attrs_before.setdefault(model._name, set(default_attrs)).update(
                vars(model)
            )
        cls.gated_group = cls.env["res.groups"].create({"name": "SpecView Gated"})
        cls.env["ir.model.data"].create(
            {
                "module": "spec_driven_model",
                "name": "group_specview_gated",
                "model": "res.groups",
                "res_id": cls.gated_group.id,
            }
        )
        cls.env["ir.model.access"].create(
            {
                "name": "specview.doc.user",
                "model_id": cls.env["ir.model"]._get("specview.10.doc").id,
                "group_id": cls.env.ref("base.group_user").id,
                "perm_read": True,
                "perm_write": True,
                "perm_create": True,
                "perm_unlink": True,
            }
        )

    def _form_fields(self, arch):
        return set(etree.fromstring(arch).xpath("//field/@name"))

    def test_default_form_is_generated_from_the_schema(self):
        """A model with no stored form gets its form from the spec tree."""
        result = self.env["specview.10.doc"].get_view(view_type="form")
        tree = etree.fromstring(result["arch"])
        names = self._form_fields(result["arch"])
        # simple field and stacked group leaves are rendered
        self.assertIn("specview10_name", names)
        self.assertIn("specview10_code", names)
        self.assertIn("specview10_note", names)
        # the gated group is not shown to a user outside its group
        self.assertNotIn("specview10_secret", names)
        # every rendered field belongs to the model, and the field map of the
        # generated view carries them (the web client reads that map)
        model_fields = self.env["specview.10.doc"]._fields
        for name in names:
            self.assertIn(name, model_fields, f"unknown field in arch: {name}")
        self.assertIn("specview10_name", result["models"]["specview.10.doc"])
        # xsd_required fields are required in the view, without making the
        # database column mandatory
        name_node = tree.xpath("//field[@name='specview10_name']")[0]
        self.assertEqual(name_node.get("required"), "1")
        code_node = tree.xpath("//field[@name='specview10_code']")[0]
        self.assertEqual(code_node.get("required"), "1")
        self.assertFalse(model_fields["specview10_name"].required)
        # the field settings are applied
        note_node = tree.xpath("//field[@name='specview10_note']")[0]
        self.assertEqual(note_node.get("placeholder"), "Type a note")
        # the generated page carries the title from the mixin hook
        self.assertIn("SpecView Extra Fields", result["arch"])

    def _create_form_view(self):
        return self.env["ir.ui.view"].create(
            {
                "name": "specview.10.doc.test.form",
                "model": "specview.10.doc",
                "type": "form",
                "arch": (
                    "<form><sheet><notebook>"
                    '<page name="own" string="Own">'
                    '<field name="specview10_name"/>'
                    "</page>"
                    "</notebook></sheet></form>"
                ),
            }
        )

    def test_injects_a_page_with_the_missing_fields(self):
        """The fragment is added to an existing form, without the shown ones."""
        view = self._create_form_view()
        result = self.env["specview.10.doc"].get_view(view.id, view_type="form")
        tree = etree.fromstring(result["arch"])
        names = self._form_fields(result["arch"])
        self.assertIn("Own", tree.xpath("//page/@string"))
        self.assertIn("SpecView Extra Fields", tree.xpath("//page/@string"))
        self.assertIn("specview10_code", names)
        self.assertIn("specview10_note", names)
        # specview10_name is already in the own page: not generated twice
        generated_names = set(
            tree.xpath(
                "//page[@string='SpecView Extra Fields']//field/@name"
            )
        )
        self.assertNotIn("specview10_name", generated_names)

    def test_group_gates_the_generated_fields(self):
        view = self._create_form_view()
        model = self.env["specview.10.doc"]
        admin_arch = model.get_view(view.id, view_type="form")["arch"]
        self.assertNotIn("specview10_secret", self._form_fields(admin_arch))

        # join the group: the cached view still carries the gated node, Odoo
        # resolves it per user when get_view post-processes the access rights
        self.env.user.write({"groups_id": [(4, self.gated_group.id)]})
        member_arch = model.get_view(view.id, view_type="form")["arch"]
        self.assertIn("specview10_secret", self._form_fields(member_arch))

    def test_default_spec_form_arch_is_valid(self):
        model = self.env["specview.10.doc"]
        arch = model._build_default_spec_form_arch("specview10")
        tree = etree.fromstring(arch)
        self.assertEqual(tree.tag, "form")
        for name in tree.xpath("//field/@name"):
            self.assertIn(name, model._fields, f"unknown field in arch: {name}")

    def test_list_view_is_not_touched(self):
        """Only form views get the generated fields; list views stay as written."""
        view = self.env["ir.ui.view"].create(
            {
                "name": "specview.10.doc.test.list",
                "model": "specview.10.doc",
                "type": "list",
                "arch": '<list><field name="specview10_name"/></list>',
            }
        )
        res = self.env["specview.10.doc"].get_view(view.id, view_type="list")
        names = self._form_fields(res["arch"])
        self.assertEqual(names, {"specview10_name"})
        self.assertNotIn("SpecView Extra Fields", res["arch"])

    def test_mixin_does_not_shadow_the_model_description(self):
        from odoo.addons.spec_driven_model.models import spec_view

        self.assertNotIn("_description", spec_view.SpecViewMixin.__dict__)
