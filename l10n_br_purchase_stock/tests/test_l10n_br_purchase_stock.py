# @ 2019 Akretion - www.akretion.com.br -
#   Magno Costa <magno.costa@akretion.com.br>
#   Renato Lima <renato.lima@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import Form, tagged

from odoo.addons.l10n_br_stock_account.tests.tools import (
    create_br_journal_and_set_fiscal_ops,
)
from odoo.addons.stock_picking_invoicing.tests.tools import (
    create_with_form_inv_onshipping,
    create_with_form_pck_backorder,
    create_with_form_return_picking,
)

from .common import TestBRPurchaseStockPckInvCommon
from .tools import create_purchase_order


@tagged("post_install", "-at_install")
class L10nBrPurchaseStockTest(TestBRPurchaseStockPckInvCommon):
    """Test the l10n_br_purchase_stock module.
    The parent class creates the company used by the tests and all the data
    they need -- partners, products, purchase orders, fiscal operations and
    the purchase journal -- so the tests are independent from demo data.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # Purchase Orders used only by the tests of this class (the common
        # only creates the Company configuration, the Suppliers and Products)
        cls.purchase_order_br_1 = create_purchase_order(
            cls.env,
            cls.po_vals,
            cls.po_line_product_1
            + cls.po_line_section
            + cls.po_line_note
            + cls.po_line_product_2,
        )
        cls.purchase_order_br_2 = create_purchase_order(
            cls.env,
            cls.po_vals,
            cls.po_line_product_1
            + cls.po_line_section
            + cls.po_line_note
            + cls.po_line_product_2,
        )
        # Service only Order and Service and Product Order, used by the
        # Create Bill button test
        cls.purchase_order_br_service = create_purchase_order(
            cls.env, cls.po_vals, cls.po_line_product_service
        )
        cls.purchase_order_br_service_product = create_purchase_order(
            cls.env,
            cls.po_vals,
            cls.po_line_product_service + cls.po_line_product_2,
        )
        # International/Commercial case: Order without Fiscal Operation
        cls.purchase_order_international = create_purchase_order(
            cls.env,
            cls.po_vals | {"fiscal_operation_id": False},
            cls.po_line_product_1,
        )
        # Orders with Invoicing and Delivery Contact
        cls.purchase_order_br_invoice_address = create_purchase_order(
            cls.env,
            cls.po_vals | {"partner_id": cls.partner_br_supplier_invoice},
            cls.po_line_product_1,
        )
        # The Order is created with the Supplier Delivery Contact (it is the
        # one `_prepare_picking` uses as the Picking Partner)
        cls.purchase_order_br_delivery_address = create_purchase_order(
            cls.env,
            cls.po_vals | {"partner_id": cls.partner_br_supplier_delivery_address},
            cls.po_line_product_1,
        )

    def create_purchase_invoice(self, pickings):
        """Invoice the Picking(s) of Purchase Orders and check the Vendor Bill.

        It does not use the common `invoice_pickings`/`check_br_invoice_created`:
        those Price assertions assume the Cost Price of an Outgoing Picking
        without a Sale Order, while here the Price comes from the Purchase
        Order Line (see the stock.move `_get_price_unit_invoice`).
        The `tax_ids` (accounting tax) is only checked in test_02: the default
        Company does not load the fiscal group -> account.tax map, so the
        field is empty; `fiscal_tax_ids` is what covers the localization
        taxes.
        """
        invoices = create_with_form_inv_onshipping(self.env, pickings)
        self.assertEqual(invoices.move_type, "in_invoice")
        for picking in pickings:
            self.assertEqual(picking.invoice_state, "invoiced")
            self.assertIn(invoices, picking.invoice_ids)
            self.assertIn(picking, invoices.picking_ids)
        self.assertTrue(
            invoices.fiscal_document_id,
            "Brazilian Purchase Invoice should has Fiscal Document.",
        )
        for line in invoices.invoice_line_ids.filtered("product_id"):
            self.assertTrue(line.purchase_line_id, "Missing Purchase Line.")
            self.assertTrue(line.fiscal_operation_id, "Missing Fiscal Operation.")
            self.assertTrue(
                line.fiscal_operation_line_id, "Missing Fiscal Operation Line."
            )

        return invoices

    def post_invoice(self, invoice, document_number="123"):
        """Post the Invoice informing the Fiscal Document Serie/Number."""
        invoice.document_serie = "1"
        invoice.document_number = document_number
        invoice.action_post()
        self.assertEqual(invoice.state, "posted", "Invoice should be in state Posted")

    def test_01_grouping_pickings(self):
        """Grouped Invoice of 2 Purchase Orders and the Return of one of them.
        Two Purchase Orders with two Product Lines each (plus Section and
        Note) invoiced together by the Wizard: the Invoice is created by the
        Picking and the Lines are linked to the Order Lines (`_get_move_key`
        includes the `purchase_line_id`), with the Purchase Order Unit Price.
        Then one Order is Returned, receiving the return Fiscal Operation
        ("Purchase Return") and being invoiced as in_refund.
        """
        # 1) Two Purchase Orders, their Pickings and the grouped Invoice
        purchase_1 = self.purchase_order_br_1
        purchase_1.button_confirm()
        picking_1 = purchase_1.picking_ids
        self.assertEqual(
            picking_1.invoice_state,
            "2binvoiced",
            "Error to inform Invoice State.",
        )
        self.validate_picking(picking_1)
        self.assertEqual(
            purchase_1.invoice_status,
            "to invoice",
            "Error in compute field invoice_status, before create invoice by Picking.",
        )

        purchase_2 = self.purchase_order_br_2
        purchase_2.button_confirm()
        picking_2 = purchase_2.picking_ids
        self.validate_picking(picking_2)

        invoice = self.create_purchase_invoice(picking_1 | picking_2)
        # Grouped Invoice
        self.assertEqual(len(invoice), 1)
        self.assertIn(picking_1, invoice.picking_ids)
        self.assertIn(picking_2, invoice.picking_ids)
        # The Order manual additional data/Notes are merged into the Invoice
        # (see `_build_invoice_values_from_pickings`)
        self.assertIn(purchase_1.notes, invoice.narration)
        self.assertIn(purchase_2.notes, invoice.narration)

        # Validate the price_unit used in each Invoice line
        for inv_line in invoice.invoice_line_ids.filtered("product_id"):
            self.assertEqual(
                inv_line.price_unit,
                inv_line.purchase_line_id.price_unit,
                "The Price Unit of the Invoice Line should be the one of the"
                " Purchase Order Line.",
            )
            self.assertTrue(inv_line.fiscal_tax_ids, "Error to map fiscal taxes.")

        # Section and Note Lines: one of each per Purchase Order
        section_lines = invoice.invoice_line_ids.filtered(
            lambda ln: ln.display_type == "line_section"
        )
        self.assertEqual(len(section_lines), 2)
        note_lines = invoice.invoice_line_ids.filtered(
            lambda ln: ln.display_type == "line_note"
        )
        self.assertEqual(len(note_lines), 2)

        self.post_invoice(invoice)
        # The Order Invoiced Quantity is updated
        for line in purchase_1.order_line.filtered("product_id"):
            self.assertEqual(line.product_qty, line.qty_invoiced)

        # 2) Purchase Order Return (in_refund)
        picking_devolution = self.run_picking_devolution(picking_1)
        invoice_devolution = create_with_form_inv_onshipping(
            self.env, picking_devolution
        )
        self.assertEqual(invoice_devolution.move_type, "in_refund")
        self.assertTrue(
            invoice_devolution.fiscal_document_id,
            "Brazilian Refund should has Fiscal Document.",
        )
        self.post_invoice(invoice_devolution, document_number="124")
        self.assertGreater(
            invoice_devolution.amount_total,
            0.0,
            "Brazilian Refund Invoice should have a value.",
        )
        # The Return deducts the returned quantity from the Invoiced Quantity
        for line in purchase_1.order_line.filtered("product_id"):
            returned_qty = sum(
                picking_devolution.move_ids.filtered(
                    lambda mv, line=line: mv.product_id == line.product_id
                ).mapped("quantity")
            )
            self.assertEqual(line.product_qty - returned_qty, line.qty_invoiced)

    def test_02_purchase_order_lucro_presumido(self):
        """Test Purchase Order for company Lucro Presumido.
        It is the company that has the accounting Taxes (`tax_ids`) mapped
        from the Fiscal Taxes, so this is where the Fiscal Tax -> Accounting
        Tax mapping is checked in the Invoice Line.
        """
        company_lp = self.create_empresa_lucro_presumido()
        self._change_user_company(company_lp)
        company_lp.purchase_invoicing_policy = "stock_picking"
        company_lp.purchase_fiscal_operation_id = self.op_compras
        create_br_journal_and_set_fiscal_ops(
            self.env,
            company_lp,
            self.op_compras | self.op_devolucao_compras,
            journal_type="purchase",
        )

        purchase = create_purchase_order(
            self.env,
            self.po_vals | {"company_id": company_lp},
            self.po_line_product_1 + self.po_line_product_2,
        )
        purchase.button_confirm()
        picking = purchase.picking_ids
        picking.set_to_be_invoiced()
        self.assertEqual(
            picking.invoice_state,
            "2binvoiced",
            "Error to inform Invoice State.",
        )
        self.validate_picking(picking)
        self.assertEqual(
            purchase.invoice_status,
            "to invoice",
            "Error in compute field invoice_status, before create invoice by Picking.",
        )

        invoice = self.create_purchase_invoice(picking)
        for inv_line in invoice.invoice_line_ids.filtered("product_id"):
            # `tax_ids` (ACCOUNTING tax) is only filled in the Company that has
            # the fiscal group -> account.tax map: `create_empresa_lucro_presumido`
            # creates the Company through `create_br_minimal_chart`, which loads
            # the plan taxes (`load_fiscal_taxes`). In the default Company that
            # map does not exist and the field is empty -- see
            # `check_br_invoice_created` in the l10n_br_stock_account common.
            self.assertTrue(
                inv_line.tax_ids,
                "Error to map Purchase Tax in invoice.line.",
            )
            self.assertEqual(
                inv_line.price_unit,
                inv_line.purchase_line_id.price_unit,
                "The Price Unit of the Invoice Line should be the one of the"
                " Purchase Order Line.",
            )

        self.post_invoice(invoice, document_number="1234")

    def test_03_button_create_bill_in_view(self):
        """Test Field to make Button Create Bill invisible."""
        # Draft Purchase Order case
        self.assertTrue(
            self.purchase_order_br_1.button_create_invoice_invisible,
            "Field to make invisible the Button Create Bill should be"
            " invisible when Purchase Order is not in state Purchase or Done.",
        )
        # Products only case: the Invoice is created by the Picking
        self.purchase_order_br_1.button_confirm()
        self.assertTrue(
            self.purchase_order_br_1.button_create_invoice_invisible,
            "Field to make invisible the button Create Bill should be"
            " invisible when Purchase Order has only products.",
        )
        # Services only case
        self.purchase_order_br_service.button_confirm()
        self.assertFalse(
            self.purchase_order_br_service.button_create_invoice_invisible,
            "Field to make invisible the Button Create Bill should be"
            " False when the Purchase Order has only Services.",
        )
        # Service and Product case
        self.purchase_order_br_service_product.button_confirm()
        self.assertFalse(
            self.purchase_order_br_service_product.button_create_invoice_invisible,
            "Field to make invisible the Button Create Bill should be"
            " False when the Purchase Order has Service and Product.",
        )

    def test_04_compatible_with_international_case(self):
        """Test of compatible with international case or without Fiscal Operation,
        create Invoice but not for Brazil."""
        po_international = self.purchase_order_international
        self.assertFalse(po_international.fiscal_operation_id)
        po_international.button_confirm()
        picking = po_international.picking_ids
        # International/Commercial case: without Fiscal Operation
        self.assertFalse(picking.fiscal_operation_id)
        # The Order without Fiscal Operation can not bring a Fiscal Operation
        # to the Picking (see `_get_default_fiscal_operation`)
        self.assertFalse(picking._get_default_fiscal_operation())
        self.validate_picking(picking)
        for move in picking.move_ids:
            self.assertFalse(move.fiscal_operation_id)
            self.assertFalse(move.fiscal_operation_line_id)

        invoice = create_with_form_inv_onshipping(self.env, picking)
        self.assertEqual(invoice.move_type, "in_invoice")
        # The Invoice is not Posted, as in the l10n_br_purchase test: without
        # Fiscal Operation it has no Fiscal Document, which is what is checked
        # here (the Purchase Journal has no fiscal document numbering)
        # International case should not have an associated Fiscal Document
        self.assertFalse(
            invoice.fiscal_document_id,
            "International case should not has Fiscal Document.",
        )

        # Return test
        picking_devolution = create_with_form_return_picking(self.env, picking)
        self.validate_picking(picking_devolution)
        self.assertFalse(picking_devolution.fiscal_operation_id)
        invoice_devolution = create_with_form_inv_onshipping(
            self.env, picking_devolution
        )
        self.assertEqual(invoice_devolution.move_type, "in_refund")
        self.assertFalse(
            invoice_devolution.fiscal_document_id,
            "International case should not has Fiscal Document.",
        )

    def test_05_purchase_with_partner_to_invoice(self):
        """The Picking Invoice uses the Supplier Invoicing Address.
        The Purchase Order is created with a Supplier that has an Invoicing
        Contact: the Invoice is created with that Contact and the Picking
        Supplier goes to the `partner_shipping_id`.
        """
        purchase = self.purchase_order_br_invoice_address
        purchase.button_confirm()
        picking = purchase.picking_ids
        self.assertEqual(picking.partner_id, self.partner_br_supplier_invoice)
        self.assertEqual(
            picking._get_partner_to_invoice(),
            self.partner_br_supplier_invoice_address.id,
        )
        self.validate_picking(picking)

        invoice = self.create_purchase_invoice(picking)
        self.assertEqual(invoice.partner_id, self.partner_br_supplier_invoice_address)
        self.assertNotEqual(
            invoice.partner_id,
            purchase.partner_id,
            "The Invoice should be created with the Partner to Invoice.",
        )
        self.assertEqual(
            invoice.partner_shipping_id,
            picking.partner_id,
            "The Invoice should be created with Partner to Shipping.",
        )

        # Case where the Order is created with the Invoicing Contact itself
        purchase_2 = create_purchase_order(
            self.env,
            self.po_vals | {"partner_id": self.partner_br_supplier_invoice_address},
            self.po_line_product_1,
        )
        purchase_2.button_confirm()
        picking_2 = purchase_2.picking_ids
        self.validate_picking(picking_2)
        invoice_2 = self.create_purchase_invoice(picking_2)
        self.assertEqual(
            invoice_2.partner_id,
            purchase_2.partner_id,
            "The Partner in Purchase and Invoice should be the same.",
        )
        self.assertEqual(
            invoice_2.partner_shipping_id,
            picking_2.partner_id,
            "The Invoice should be created with Partner to Shipping.",
        )

    def test_06_purchase_with_partner_to_shipping(self):
        """The Picking Invoice uses the Delivery Contact as Address.
        The Purchase Order is created with a Delivery Contact as Partner,
        which is the Picking Partner: the Invoice is created with the
        Supplier Invoicing Address and the Delivery Contact goes to the
        `partner_shipping_id`.
        """
        purchase = self.purchase_order_br_delivery_address
        purchase.button_confirm()
        picking = purchase.picking_ids
        self.assertEqual(
            picking.partner_id,
            self.partner_br_supplier_delivery_address,
            "The Picking should be created with the Partner to Delivery.",
        )
        self.validate_picking(picking)

        invoice = self.create_purchase_invoice(picking)
        self.assertEqual(
            invoice.partner_shipping_id,
            self.partner_br_supplier_delivery_address,
            "The Invoice should be created with the Partner to Delivery.",
        )
        self.assertEqual(
            invoice.partner_id,
            self.partner_br_supplier_delivery_invoice_address,
            "The Invoice should be created with the Partner to Invoice.",
        )
        self.assertNotEqual(invoice.partner_id, purchase.partner_id)

        # Case where the Order uses the main Partner, which has a Delivery
        # Contact not informed in the Order: the Picking Partner is the main
        # one and the Invoice keeps it (there is no Invoicing Contact)
        purchase_2 = create_purchase_order(
            self.env,
            self.po_vals | {"partner_id": self.partner_br_supplier_delivery_only},
            self.po_line_product_1,
        )
        purchase_2.button_confirm()
        picking_2 = purchase_2.picking_ids
        self.assertEqual(
            picking_2.partner_id,
            self.partner_br_supplier_delivery_only,
            "The Picking should keep the main Partner.",
        )
        self.validate_picking(picking_2)
        invoice_2 = self.create_purchase_invoice(picking_2)
        self.assertEqual(
            invoice_2.partner_id,
            self.partner_br_supplier_delivery_only,
            "The Invoice should keep the main Partner.",
        )
        self.assertEqual(
            invoice_2.partner_shipping_id,
            invoice_2.partner_id,
            "The Invoice Partner and Partner to Shipping should be the same.",
        )

    def test_07_default_fiscal_operation_comes_from_purchase_order(self):
        """The Picking default Fiscal Operation comes from the Purchase Order.
        - Order without Fiscal Operation: keeps the super decision;
        - Order with a Fiscal Operation different from the super one: uses
          the Order one (see the stock.picking `_get_default_fiscal_operation`);
        - Even if the onchange brings a default Fiscal Operation, when there
          is an associated Purchase Order it must use the Order one.
        """
        purchase = self.purchase_order_br_1
        purchase.button_confirm()
        picking = purchase.picking_ids
        self.assertEqual(
            picking.fiscal_operation_id,
            purchase.fiscal_operation_id,
            "The Picking should get the Fiscal Operation of the Purchase Order.",
        )
        self.validate_picking(picking)

        # Changing the Company default Fiscal Operation to force the difference
        picking.company_id.stock_in_fiscal_operation_id = False
        picking_form = Form(picking)
        picking_form.invoice_state = "none"
        picking_form.invoice_state = "2binvoiced"
        self.assertEqual(
            purchase.fiscal_operation_id,
            picking.fiscal_operation_id,
            "The Legal Operation of the Purchase Order should be kept.",
        )
        picking_form.save()

        # The super decision (Picking Type/Company) is also the Order one
        picking.picking_type_id.fiscal_operation_id = purchase.fiscal_operation_id
        self.assertEqual(
            picking._get_default_fiscal_operation(), purchase.fiscal_operation_id
        )

    def test_08_move_keeps_price_unit_of_purchase_line(self):
        """The Invoice uses the Purchase Order Line Price.
        The stock.move `_get_price_unit_invoice` is covered with a different
        value informed in the Stock Move: the Purchase Order Line Price has
        priority (see the module models/stock_move.py).
        """
        purchase = self.purchase_order_br_1
        purchase.button_confirm()
        picking = purchase.picking_ids
        for move in picking.move_ids:
            move.price_unit = 123.0
        self.validate_picking(picking)
        for move in picking.move_ids:
            # The value informed in the Move is kept (the Order is the one
            # with priority when creating the Invoice)
            self.assertEqual(move.price_unit, 123.0)
            self.assertEqual(
                move._get_price_unit_invoice("in_invoice", picking.partner_id),
                move.purchase_line_id.price_unit,
                "The Price Unit of the Purchase Order Line should have priority.",
            )

        invoice = self.create_purchase_invoice(picking)
        for inv_line in invoice.invoice_line_ids.filtered("product_id"):
            self.assertEqual(
                inv_line.price_unit,
                inv_line.purchase_line_id.price_unit,
                "The Invoice Line should use the price of the Purchase Line,"
                " not the one informed in the Stock Move.",
            )

    TAX_FIELDS = (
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
        "amount_tax_included",
        "amount_tax_not_included",
        "amount_tax_withholding",
    )

    def _assert_tax_fields_match_recompute(self, invoice_lines):
        """Assert the stored tax fields match a fresh recompute."""
        for invoice_line in invoice_lines:
            fiscal_line = invoice_line.fiscal_document_line_id
            stored = {name: fiscal_line[name] for name in self.TAX_FIELDS}
            fiscal_line._compute_tax_fields()
            for name, value in stored.items():
                self.assertAlmostEqual(
                    fiscal_line[name],
                    value,
                    2,
                    f"{name} differs after recompute: stored={value}, "
                    f"recomputed={fiscal_line[name]}",
                )

    def _lucro_presumido_company(self):
        """Lucro Presumido Company set up for the Picking invoicing."""
        company_lp = self.create_empresa_lucro_presumido()
        self._change_user_company(company_lp)
        company_lp.purchase_invoicing_policy = "stock_picking"
        company_lp.purchase_fiscal_operation_id = self.op_compras
        create_br_journal_and_set_fiscal_ops(
            self.env,
            company_lp,
            self.op_compras | self.op_devolucao_compras,
            journal_type="purchase",
        )
        return company_lp

    def _receive_half(self, purchase):
        """Confirm the order and receive half of every line."""
        purchase.button_confirm()
        picking = purchase.picking_ids
        picking.set_to_be_invoiced()
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty / 2.0
        create_with_form_pck_backorder(self.env, picking)
        self.assertEqual(picking.state, "done")
        return picking

    def test_09_partial_receipt_invoice_from_picking(self):
        """Invoice a partial receipt: taxes must follow the received quantity.

        The values copied from the purchase order line stay on the ordered
        quantity, leaving the fiscal amounts and the journal entry tax lines
        calculated on different quantities, so the entry did not balance.
        """
        company_lp = self._lucro_presumido_company()
        purchase = create_purchase_order(
            self.env,
            self.po_vals | {"company_id": company_lp},
            self.po_line_product_1 + self.po_line_product_2,
        )
        picking = self._receive_half(purchase)

        invoice = self.create_purchase_invoice(picking)
        invoice_lines = invoice.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        self.assertTrue(invoice_lines, "Invoice must have product lines")
        for invoice_line in invoice_lines:
            self.assertLess(
                invoice_line.quantity,
                invoice_line.purchase_line_id.product_qty,
                "The invoice must hold the received quantity, not the ordered one.",
            )
        self._assert_tax_fields_match_recompute(invoice_lines)
        self.assertAlmostEqual(
            sum(invoice.line_ids.mapped("balance")),
            0.0,
            2,
            "The journal entry must be balanced.",
        )

        self.post_invoice(invoice, document_number="4321")

    def test_10_partial_receipt_bill_from_purchase_order(self):
        """Bill on received quantities: taxes must follow the received one."""
        company_lp = self._lucro_presumido_company()
        purchase = create_purchase_order(
            self.env,
            self.po_vals | {"company_id": company_lp},
            self.po_line_product_1 + self.po_line_product_2,
        )
        purchase.order_line.product_id.purchase_method = "receive"
        self._receive_half(purchase)

        order_lines = purchase.order_line.filtered(lambda line: not line.display_type)
        for order_line in order_lines:
            self.assertLess(
                order_line.qty_to_invoice,
                order_line.product_qty,
                "Only the received quantity should be pending invoicing.",
            )

        purchase.action_create_invoice()
        invoice = purchase.invoice_ids
        invoice_lines = invoice.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        self.assertTrue(invoice_lines, "Bill must have product lines")
        self._assert_tax_fields_match_recompute(invoice_lines)
        self.assertAlmostEqual(
            sum(invoice.line_ids.mapped("balance")),
            0.0,
            2,
            "The journal entry must be balanced.",
        )

    def _conversion_purchase(self, factor=10):
        self._change_user_company(self.env.ref("l10n_br_base.empresa_lucro_presumido"))
        purchase = self.env.ref(
            "l10n_br_purchase_stock.lucro_presumido_po_only_products_1"
        )
        # Isolate the unit conversion from fixed ancillary costs, which do
        # not necessarily scale with a partial receipt.
        purchase.write(
            {
                name: 0
                for name in (
                    "amount_freight_value",
                    "amount_insurance_value",
                    "amount_other_value",
                )
                if name in purchase._fields
            }
        )
        lines = purchase.order_line.filtered(lambda line: not line.display_type)
        lines.write({"freight_value": 0, "insurance_value": 0, "other_value": 0})
        source = lines.sorted("id")[:1]
        source.write(
            {
                "fiscal_quantity": source.product_qty * factor,
                "fiscal_price": source.price_unit / factor,
            }
        )
        self.env.flush_all()
        return purchase, lines, source

    def _bill_with_manual_fiscal_conversion(self, partial):
        purchase, lines, source = self._conversion_purchase()
        fiscal_quantity = source.fiscal_quantity
        fiscal_price = source.fiscal_price
        icms = source.icms_value
        self.assertGreater(icms, 0)
        for line in lines:
            line.product_id.purchase_method = "receive" if partial else "purchase"
        if partial:
            self._receive_half(purchase)
        else:
            purchase.button_confirm()
        purchase.action_create_invoice()
        invoice = purchase.invoice_ids
        self.assertEqual(len(invoice), 1)
        target = invoice.invoice_line_ids.filtered(
            lambda line: line.purchase_line_id == source
        )
        self.assertEqual(len(target), 1)
        ratio = 0.5 if partial else 1.0
        self.env.flush_all()
        with self.subTest(field="fiscal_quantity"):
            self.assertAlmostEqual(target.fiscal_quantity, fiscal_quantity * ratio)
        with self.subTest(field="fiscal_price"):
            self.assertAlmostEqual(target.fiscal_price, fiscal_price)
        with self.subTest(field="icms"):
            self.assertAlmostEqual(target.icms_value, icms * ratio, 2)
        with self.subTest(field="balanced"):
            self.assertAlmostEqual(sum(invoice.line_ids.mapped("balance")), 0, 2)

    def test_full_bill_keeps_manual_fiscal_conversion(self):
        self._bill_with_manual_fiscal_conversion(partial=False)

    def test_partial_bill_scales_manual_fiscal_conversion(self):
        self._bill_with_manual_fiscal_conversion(partial=True)

    def test_second_partial_bill_finishes_source_conversion(self):
        purchase, lines, source = self._conversion_purchase()
        expected_quantity = source.fiscal_quantity
        expected_price = source.fiscal_price
        expected_icms = source.icms_value
        lines.product_id.purchase_method = "receive"
        self._receive_half(purchase)
        purchase.action_create_invoice()
        first = purchase.invoice_ids
        backorder = purchase.picking_ids.filtered(
            lambda picking: picking.state not in ("done", "cancel")
        )
        self.assertTrue(backorder)
        self.picking_move_state(backorder)
        purchase.action_create_invoice()
        second = purchase.invoice_ids - first
        self.assertEqual(len(second), 1)
        targets = (first | second).invoice_line_ids.filtered(
            lambda line: line.purchase_line_id == source
        )
        self.env.flush_all()
        self.assertEqual(len(targets), 2)
        for target in targets:
            self.assertAlmostEqual(target.fiscal_quantity, expected_quantity / 2)
            self.assertAlmostEqual(target.fiscal_price, expected_price)
            self.assertLessEqual(
                abs(target.icms_value - expected_icms / 2),
                purchase.currency_id.rounding,
            )
        self.assertAlmostEqual(
            sum(targets.mapped("fiscal_quantity")), expected_quantity
        )
        self.assertAlmostEqual(source.qty_invoiced, source.product_qty)
        self.assertAlmostEqual(source.qty_to_invoice, 0)
        self._assert_tax_fields_match_recompute(targets)
        for invoice in first | second:
            self.assertAlmostEqual(sum(invoice.line_ids.mapped("balance")), 0, 2)

    def test_zero_source_fiscal_quantity_keeps_received_bill_values(self):
        purchase, lines, source = self._conversion_purchase(factor=1)
        expected_base = source.icms_base / 2
        expected_icms = source.icms_value / 2
        expected_price = source.price_unit
        lines.product_id.purchase_method = "receive"
        source.fiscal_quantity = 0
        self.env.flush_all()
        self._receive_half(purchase)
        purchase.action_create_invoice()
        target = purchase.invoice_ids.invoice_line_ids.filtered(
            lambda line: line.purchase_line_id == source
        )
        self.env.flush_all()
        self.assertEqual(source.fiscal_quantity, 0)
        self.assertAlmostEqual(target.fiscal_quantity, source.product_qty / 2)
        self.assertAlmostEqual(target.fiscal_price, expected_price)
        self.assertAlmostEqual(target.icms_base, expected_base, 2)
        self.assertAlmostEqual(target.icms_value, expected_icms, 2)
        self.assertGreater(target.fiscal_amount_total, 0)
        self.assertAlmostEqual(sum(target.move_id.line_ids.mapped("balance")), 0, 2)

    def test_different_fiscal_uom_categories_keep_prepared_bill_values(self):
        purchase, lines, source = self._conversion_purchase()
        unit = self.env.ref("uom.product_uom_unit")
        kg = self.env.ref("uom.product_uom_kgm")
        source.uot_id = kg
        self.env.flush_all()
        expected_quantity = source.fiscal_quantity / 2
        expected_base = source.icms_base / 2
        expected_icms = source.icms_value / 2
        purchase.button_confirm()
        values = source._prepare_account_move_line()
        values.update(
            quantity=source.product_qty / 2,
            uot_id=unit.id,
            fiscal_quantity=expected_quantity,
        )
        header = purchase._prepare_invoice()
        header["invoice_line_ids"] = [(0, 0, values)]
        invoice = (
            self.env["account.move"]
            .with_context(l10n_br_fiscal_active=True, default_move_type="in_invoice")
            .create(header)
        )
        target = invoice.invoice_line_ids.filtered(
            lambda line: line.purchase_line_id == source
        )
        self.env.flush_all()
        self.assertEqual(source.uot_id, kg)
        self.assertEqual(target.uot_id, unit)
        self.assertAlmostEqual(target.fiscal_quantity, expected_quantity)
        self.assertAlmostEqual(target.icms_base, expected_base, 2)
        self.assertAlmostEqual(target.icms_value, expected_icms, 2)
        self.assertGreater(target.fiscal_amount_total, 0)
        self.assertAlmostEqual(sum(invoice.line_ids.mapped("balance")), 0, 2)
