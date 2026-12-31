from odoo.tests import TransactionCase, tagged

from .test_l10n_br_sale import L10nBrSaleBaseTest


@tagged("post_install", "-at_install")
class TestL10nBrSale(L10nBrSaleBaseTest, TransactionCase):
    __test__ = True
    allow_inherited_tests_method = True

    company_ref = "l10n_br_base.empresa_lucro_presumido"
    so_products_ref = "l10n_br_sale.lc_so_only_products"
    so_services_ref = "l10n_br_sale.lc_so_only_services"
    so_product_service_ref = "l10n_br_sale.lc_so_product_service"

    def test_invoice_document_type_from_order(self):
        self._change_user_company(self.company)
        nfce = self.env.ref("l10n_br_fiscal.document_65")
        self.so_product_service.document_type_id = nfce
        self.so_product_service.action_confirm()
        self.so_product_service._create_invoices(final=True)

        invoices = self.so_product_service.invoice_ids
        product_invoice = invoices.filtered(lambda inv: inv.document_type_id == nfce)
        self.assertEqual(
            product_invoice.document_serie_id,
            self.env.ref("l10n_br_fiscal.empresa_lc_document_65_serie_1"),
        )
        # the document type of the operation line still prevails
        self.assertEqual(
            (invoices - product_invoice).document_type_id,
            self.env.ref("l10n_br_fiscal.document_SE"),
        )

    def test_partial_invoice_fiscal_quantity(self):
        """Test fiscal fields on partial invoices with delivery policy."""
        self._change_user_company(self.company)
        self._run_sale_order_onchanges(self.so_products)
        so_lines = self.so_products.order_line.filtered(
            lambda line: not line.display_type
        )
        self.assertTrue(so_lines, "SO must have product lines")
        for line in so_lines:
            self._run_sale_line_onchanges(line)
            line.product_id.invoice_policy = "delivery"

        self.so_products.action_confirm()

        for line in so_lines:
            line.qty_delivered = line.product_uom_qty / 2.0

        self.so_products._create_invoices()
        first_invoice = self.so_products.invoice_ids[0]
        inv_lines = first_invoice.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        self.assertTrue(inv_lines, "Invoice must have product lines")
        for inv_line in inv_lines:
            so_line = inv_line.sale_line_ids[0]
            uot_factor = so_line.product_id.uot_factor or 1.0
            expected_qty = so_line.product_uom_qty / 2.0
            expected_fiscal_qty = expected_qty * uot_factor
            self.assertAlmostEqual(inv_line.quantity, expected_qty, 2)
            self.assertAlmostEqual(inv_line.fiscal_quantity, expected_fiscal_qty, 2)
        self._assert_tax_fields_match_recompute(inv_lines)

        first_invoice.action_post()

        for line in so_lines:
            line.qty_delivered = line.product_uom_qty

        self.so_products._create_invoices()
        second_invoice = self.so_products.invoice_ids.filtered(
            lambda inv: inv.id != first_invoice.id
        )[0]
        inv_lines = second_invoice.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        self.assertTrue(inv_lines, "Second invoice must have product lines")
        for inv_line in inv_lines:
            so_line = inv_line.sale_line_ids[0]
            uot_factor = so_line.product_id.uot_factor or 1.0
            expected_qty = so_line.product_uom_qty / 2.0
            expected_fiscal_qty = expected_qty * uot_factor
            self.assertAlmostEqual(inv_line.quantity, expected_qty, 2)
            self.assertAlmostEqual(inv_line.fiscal_quantity, expected_fiscal_qty, 2)
        self._assert_tax_fields_match_recompute(inv_lines)

    def _assert_tax_fields_match_recompute(self, inv_lines):
        """Assert tax fields match a fresh recompute."""
        tax_fields = (
            "icms_base",
            "icms_value",
            "icmssn_base",
            "icmssn_credit_value",
            "ipi_base",
            "ipi_value",
            "pis_base",
            "pis_value",
            "cofins_base",
            "cofins_value",
        )
        for inv_line in inv_lines:
            fdl = inv_line.fiscal_document_line_id
            before = {f: fdl[f] for f in tax_fields}
            fdl._compute_tax_fields()
            for f, stored in before.items():
                self.assertAlmostEqual(
                    fdl[f],
                    stored,
                    2,
                    f"{f} differs after recompute: stored={stored}, "
                    f"recomputed={fdl[f]}",
                )

    def test_l10n_br_sale_two_services(self):
        """Services with different codes are invoiced in one document each."""
        self._change_user_company(self.company)
        sale_order = self.so_services
        self._run_sale_order_onchanges(sale_order)
        other_service = sale_order.order_line[1]
        other_service.product_id = self.env.ref("product.product_product_1")
        for line in sale_order.order_line:
            self._run_sale_line_onchanges(line)
        self.assertNotEqual(
            sale_order.order_line[0]._get_document_split_key(),
            other_service._get_document_split_key(),
        )

        sale_order.action_confirm()
        sale_order._create_invoices(final=True)
        self.assertEqual(2, sale_order.invoice_count)
        for invoice in sale_order.invoice_ids:
            self.assertEqual(1, len(invoice.invoice_line_ids.mapped("product_id")))

    def test_fiscal_position_from_operation_or_partner(self):
        sale = self.so_products.with_company(self.so_products.company_id)
        fpos_partner, fpos_operation = self.env["account.fiscal.position"].create(
            [
                {"name": "Partner", "company_id": sale.company_id.id},
                {"name": "Operation", "company_id": sale.company_id.id},
            ]
        )
        sale.partner_id.property_account_position_id = fpos_partner
        sale._onchange_fiscal_operation_id()
        self.assertEqual(sale.fiscal_position_id, fpos_partner)
        sale.fiscal_operation_id.fiscal_position_id = fpos_operation
        sale._onchange_fiscal_operation_id()
        self.assertEqual(sale.fiscal_position_id, fpos_operation)
