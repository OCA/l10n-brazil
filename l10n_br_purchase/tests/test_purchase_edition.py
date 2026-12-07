# Copyright 2026-TODAY Akretion - Raphael Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).

from odoo import Command
from odoo.tests import Form, TransactionCase, tagged

from .tools import load_purchase_fixture_files


@tagged("post_install", "-at_install")
class TestPurchaseEdition(TransactionCase):
    """
    Test basic purchase order edition through the UI to ensure the fiscal
    "decoration" works as expected on purchase.order(.line).

    This is the l10n_br_purchase counterpart of l10n_br_account's
    test_move_edition.test_in_fiscal_invoice.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # Load demo data as fixtures if not already present
        if not cls.env.ref(
            "l10n_br_base.empresa_lucro_presumido", raise_if_not_found=False
        ):
            load_purchase_fixture_files(cls.env)
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env = cls.env(
            context=dict(cls.env.context, allowed_company_ids=cls.company.ids)
        )
        cls.env.user.company_ids += cls.company
        cls.env.user.company_id = cls.company

        cls.user = cls.env["res.users"].create(
            {
                "name": "Purchase Fiscal Editor",
                "login": "po_fiscal_editor",
                "password": "po_fiscal_editor",
                "group_ids": [
                    Command.set(cls.env.user.group_ids.ids),
                    Command.link(cls.env.ref("purchase.group_purchase_manager").id),
                    Command.link(cls.env.ref("l10n_br_fiscal.group_user").id),
                    Command.link(cls.env.ref("uom.group_uom").id),
                ],
            }
        )
        companies = cls.env["res.company"].search([])
        cls.user.write(
            {
                "company_ids": [Command.set(companies.ids)],
                "company_id": cls.company.id,
            }
        )
        cls.env = cls.env(
            user=cls.user, context=dict(cls.env.context, tracking_disable=True)
        )

        # Product with a non-zero cost so fiscal tax values can be computed.
        # (core purchase recomputes price_unit from standard_price when no
        # vendor pricelist exists; a zero cost would zero-out everything.)
        cls.product_id = cls.env.ref("product.product_product_7")
        cls.product_id.standard_price = 100.0

    def test_fiscal_purchase_order(self):
        """Ensure fiscal fields are computed on a purchase order line.

        Mirrors l10n_br_account's test_in_fiscal_invoice: create a PO for the
        Lucro Presumido company via Form, add a product, and verify that
        fiscal_operation_line_id, cfop_id, fiscal_tax_ids, and the computed
        tax values (icms_value, ipi_value, etc.) are populated — both while
        the line is a NewID and after the order is saved.
        """
        partner = self.env.ref("l10n_br_base.res_partner_amd")

        po_form = Form(
            self.env["purchase.order"].with_context(
                default_company_id=self.company.id,
            )
        )
        po_form.partner_id = partner

        with po_form.order_line.new() as line_form:
            line_form.product_id = self.product_id

            # --- NewID assertions: fiscal mapping should fire live ---
            self.assertTrue(
                line_form.fiscal_operation_id,
                "fiscal_operation_id should be set by default.",
            )
            self.assertTrue(
                line_form.fiscal_operation_line_id,
                "fiscal_operation_line_id should be computed on NewID.",
            )
            self.assertTrue(
                line_form.cfop_id,
                "cfop_id should be computed on NewID.",
            )
            self.assertTrue(
                line_form.fiscal_tax_ids,
                "fiscal_tax_ids should be computed on NewID.",
            )
            self.assertTrue(
                line_form.icms_tax_id,
                "icms_tax_id should be computed on NewID.",
            )

            # price_unit comes from standard_price (100) because the core
            # purchase compute runs for this product/partner combo.
            line_form.product_qty = 10

        po = po_form.save()

        # --- Post-save assertions ---
        line = po.order_line[0]
        self.assertEqual(line.product_id, self.product_id)
        self.assertEqual(line.product_qty, 10)

        self.assertTrue(line.fiscal_operation_id)
        self.assertTrue(
            line.fiscal_operation_line_id,
            "fiscal_operation_line_id must be set after save.",
        )
        self.assertTrue(
            line.cfop_id,
            "cfop_id must be set after save.",
        )
        self.assertTrue(
            line.fiscal_tax_ids,
            "fiscal_tax_ids must be set after save.",
        )

        # The fiscal operation default_price_unit for purchase is "cost_price",
        # so price_unit should equal standard_price (100). This must NOT be
        # zeroed out by the fiscal mixin's _compute_price_unit_fiscal.
        self.assertEqual(
            line.price_unit,
            100.0,
            "price_unit should be 100 (standard_price), not 0.",
        )

        # Tax values must be computed from the non-zero price_unit.
        self.assertGreater(
            line.icms_base,
            0,
            "icms_base must be > 0 when price_unit is non-zero.",
        )
        self.assertGreater(
            line.icms_value,
            0,
            "icms_value must be > 0 when price_unit is non-zero.",
        )
        self.assertGreater(
            line.ipi_value,
            0,
            "ipi_value must be > 0 when price_unit is non-zero.",
        )

        # Fiscal totals should reflect the price.
        self.assertAlmostEqual(line.fiscal_amount_untaxed, 1000.0, places=2)

        # --- PO-level tax totals: ICMS and IPI group amounts should
        #     match the line values. ---
        self.env.flush_all()
        self.assertTrue(po.tax_totals, "tax_totals must not be empty.")
        subtotals = po.tax_totals.get("subtotals", [])
        self.assertTrue(subtotals, "tax_totals must have subtotals.")

        tax_groups = {g["group_name"]: g for g in subtotals[0]["tax_groups"]}
        self.assertIn("ICMS", tax_groups, "ICMS group missing in tax_totals.")
        self.assertIn("IPI", tax_groups, "IPI group missing in tax_totals.")

        self.assertAlmostEqual(
            tax_groups["ICMS"]["tax_amount_currency"],
            line.icms_value,
            places=2,
            msg="ICMS total at PO level must match line icms_value.",
        )
        self.assertAlmostEqual(
            tax_groups["IPI"]["tax_amount_currency"],
            line.ipi_value,
            places=2,
            msg="IPI total at PO level must match line ipi_value.",
        )

        # Manually change price_unit and verify tax values recompute.
        line.price_unit = 200
        self.assertAlmostEqual(line.icms_base, 2000.0, places=2)
        self.assertGreater(line.icms_value, 0)

    def test_line_form_fiscal_fields_not_required_for_section_and_note(self):
        """Section/note lines must be saveable in the line popup form.

        With group_line_fiscal_detail the order lines list is not editable,
        so lines are edited in the embedded form view, where the fiscal
        operation fields used to be required even for display_type lines
        (the "Add a section"/"Add a note" popup could not be saved).
        """
        self.user.write(
            {
                "groups_id": [
                    Command.link(
                        self.env.ref("l10n_br_purchase.group_line_fiscal_detail").id
                    )
                ]
            }
        )
        # raw merged arch: get_view() moves modifiers out of the attributes
        arch = self.env["purchase.order"]._get_view(view_type="form")[0]
        for fname in ("fiscal_operation_id", "fiscal_operation_line_id"):
            nodes = arch.xpath(
                f"//field[@name='order_line']/form//field[@name='{fname}']"
            )
            self.assertTrue(nodes, fname)
            required = [n.get("required") for n in nodes if n.get("required")]
            self.assertTrue(required, f"{fname} lost its required modifier")
            for expr in required:
                self.assertIn("not display_type", expr, fname)

    def test_section_and_note_saved_through_form(self):
        """Create and save a section and a note on an order with a fiscal
        operation, as a user with the line fiscal detail group."""
        self.user.write(
            {
                "groups_id": [
                    Command.link(
                        self.env.ref("l10n_br_purchase.group_line_fiscal_detail").id
                    )
                ]
            }
        )
        partner = self.env.ref("l10n_br_base.res_partner_amd")
        po_form = Form(
            self.env["purchase.order"].with_context(
                default_company_id=self.company.id,
                default_display_type="line_section",
            )
        )
        po_form.partner_id = partner
        po_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        with po_form.order_line.new() as line_form:
            line_form.name = "A section"
        po = po_form.save()
        self.assertEqual(po.order_line.display_type, "line_section")

        po_form = Form(
            po.with_context(default_display_type="line_note"),
        )
        with po_form.order_line.new() as line_form:
            line_form.name = "A note"
        po = po_form.save()
        self.assertEqual(
            po.order_line.mapped("display_type"), ["line_section", "line_note"]
        )
        self.assertEqual(po.order_line.mapped("name"), ["A section", "A note"])

    def test_line_form_fiscal_notebook_hidden_for_section_and_note(self):
        """The fiscal notebook and fiscal fields must not show on section and
        note lines, otherwise the popup autofocus lands on a fiscal field
        (tax_classification_id) and the typed text is lost."""
        self.user.write(
            {
                "groups_id": [
                    Command.link(
                        self.env.ref("l10n_br_purchase.group_line_fiscal_detail").id
                    )
                ]
            }
        )
        arch = self.env["purchase.order"]._get_view(view_type="form")[0]
        form_xpath = "//field[@name='order_line']/form"
        notebooks = arch.xpath(f"{form_xpath}//notebook[page[@name='fiscal_taxes']]")
        self.assertEqual(len(notebooks), 1)
        self.assertIn("display_type", notebooks[0].get("invisible") or "")
        for fname in (
            "fiscal_operation_id",
            "fiscal_operation_line_id",
            "cfop_id",
            "service_type_id",
        ):
            nodes = arch.xpath(f"{form_xpath}//field[@name='{fname}']")
            self.assertTrue(nodes, fname)
            for node in nodes:
                invisible = node.get("invisible") or ""
                if invisible != "1":  # skip technical always-hidden copies
                    self.assertIn("display_type", invisible, fname)

    def test_note_line_text_saved_through_line_form(self):
        """A note line created in the line popup keeps the typed text."""
        self.user.write(
            {
                "groups_id": [
                    Command.link(
                        self.env.ref("l10n_br_purchase.group_line_fiscal_detail").id
                    )
                ]
            }
        )
        po_form = Form(
            self.env["purchase.order"].with_context(
                default_company_id=self.company.id,
                default_display_type="line_note",
            )
        )
        po_form.partner_id = self.env.ref("l10n_br_base.res_partner_amd")
        po_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")
        with po_form.order_line.new() as line_form:
            line_form.name = "Deliver on site"
        po = po_form.save()
        self.assertEqual(po.order_line.display_type, "line_note")
        self.assertEqual(po.order_line.name, "Deliver on site")
