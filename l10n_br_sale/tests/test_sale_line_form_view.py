# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo.tests import TransactionCase, tagged


@tagged("post_install", "-at_install")
class TestSaleLineFormView(TransactionCase):
    def test_line_form_fiscal_fields_not_required_for_section_and_note(self):
        """The order line popup form must not require the fiscal operation
        on section and note lines."""
        # raw merged arch: get_view() moves modifiers out of the attributes
        arch = self.env["sale.order"]._get_view(view_type="form")[0]
        nodes = arch.xpath(
            "//field[@name='order_line']/form//field[@name='fiscal_operation_id']"
        )
        self.assertTrue(nodes)
        # hidden helper copies of the field (force_save) carry no modifier
        required = [n.get("required") for n in nodes if n.get("required")]
        self.assertTrue(required, "fiscal_operation_id lost its required modifier")
        for expr in required:
            self.assertIn("not display_type", expr)
