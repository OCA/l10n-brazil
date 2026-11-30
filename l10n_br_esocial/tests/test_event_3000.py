# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from lxml import etree

from odoo.tests import TransactionCase


class TestEvent3000(TransactionCase):
    """The concrete event model stacks its whole leiaute on one table."""

    def test_stacked_fields_come_from_the_schema(self):
        model = self.env["l10n_br_esocial.event.3000"]
        # ideEvento was stacked (not left as a many2one to an abstract model)
        self.assertIn("esocial3000_tpAmb", model._fields)
        self.assertIn("esocial3000_nrRecEvt", model._fields)
        self.assertIn("esocial3000_ideTrabalhador", model._fields)

    def test_create_a_remaining_event(self):
        record = self.env["l10n_br_esocial.event.3000"].create(
            {
                "esocial3000_tpAmb": "2",
                "esocial3000_procEmi": "1",
                "esocial3000_verProc": "esociallib_test",
                "esocial3000_tpInsc": "1",
                "esocial3000_nrInsc": "12345678",
                "esocial3000_tpEvento": "S-2200",
                "esocial3000_nrRecEvt": "1.2.0000000000000000001",
            }
        )
        self.assertTrue(record.id)
        self.assertEqual(record.esocial3000_tpEvento, "S-2200")

    def test_form_view_is_generated_from_the_schema(self):
        """No hand-written form: the arch comes from the spec tree."""
        model = self.env["l10n_br_esocial.event.3000"]
        arch = model.get_view(view_type="form")["arch"]
        tree = etree.fromstring(arch)
        names = set(tree.xpath("//field/@name"))
        self.assertIn("esocial3000_tpAmb", names)
        self.assertIn("esocial3000_nrRecEvt", names)
        self.assertTrue(any("S-3000" in s for s in tree.xpath("//*[@string]/@string")))

    def test_form_view_is_valid_for_the_web_client(self):
        """Every generated field must belong to the model."""
        model = self.env["l10n_br_esocial.event.3000"]
        arch = model.get_view(view_type="form")["arch"]
        for name in etree.fromstring(arch).xpath("//field/@name"):
            self.assertIn(
                name, model._fields, f"unknown field in generated view: {name}"
            )

    def test_injects_a_tab_into_an_existing_form(self):
        """The same engine adds an extra TAB to a business form (nfe/cte case)."""
        view = self.env["ir.ui.view"].create(
            {
                "name": "l10n_br_esocial.event.3000.custom.form",
                "model": "l10n_br_esocial.event.3000",
                "type": "form",
                "arch": (
                    "<form><sheet><notebook>"
                    '<page string="Own Tab"><field name="esocial3000_Id"/></page>'
                    "</notebook></sheet></form>"
                ),
            }
        )
        arch = self.env["l10n_br_esocial.event.3000"].get_view(
            view.id, view_type="form"
        )["arch"]
        pages = etree.fromstring(arch).xpath("//page/@string")
        self.assertIn("Own Tab", pages)
        self.assertTrue(
            any("S-3000" in page for page in pages),
            f"no generated S-3000 tab in {pages}",
        )
