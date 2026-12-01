# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License LGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).

from odoo.tests import TransactionCase


class TestEsocialSpecModels(TransactionCase):
    """The generated abstract models must be registered and usable."""

    def test_events_are_registered(self):
        events = [
            "esocial.1000.esocial1000",
            "esocial.1200.esocial1200",
            "esocial.2200.esocial2200",
            "esocial.3000.esocial3000",
        ]
        for model in events:
            self.assertIn(model, self.env)

    def test_root_model_fields(self):
        model = self.env["esocial.2200.esocial2200"]
        self.assertIn("esocial2200_evtAdmissao", model._fields)
        # xmldsig is skipped on purpose: the signature is applied to the
        # serialized XML, it is not part of the Odoo model tree.
        self.assertNotIn("esocial2200_signature", model._fields)

    def test_root_model_is_abstract(self):
        """Abstract models carry no table: they are meant to be inherited."""
        self.assertTrue(
            self.env["esocial.2200.esocial2200"]._abstract,
            "the generated root must stay abstract",
        )

    def test_nested_many2one_targets_the_concrete_model(self):
        field = self.env["esocial.2200.esocial2200"]._fields["esocial2200_evtAdmissao"]
        self.assertEqual(field.comodel_name, "esocial.2200.evtadmissao")

    def test_spec_module_alone_creates_no_table(self):
        """Generating a model must not materialize a table for it.

        Tables are only created for the events a business module actually
        inherits (and only for the nested groups of THAT event), so an event
        nobody uses must leave the database untouched.
        """
        self.env.cr.execute(
            "SELECT COUNT(*) FROM information_schema.tables "
            "WHERE table_name LIKE 'esocial_2200%'"
        )
        self.assertEqual(self.env.cr.fetchone()[0], 0)
