# Copyright (C) 2019-Today - Akretion (<http://www.akretion.com>).
# @author Magno Costa <magno.costa@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.exceptions import UserError
from odoo.tests import Form, tagged

from odoo.addons.stock_picking_invoicing.tests.tools import (
    create_with_form_inv_onshipping,
    create_with_form_pck_backorder,
    create_with_form_return_picking,
)

from .common import TestBrPickingInvoicingCommon
from .tools import create_br_journal_and_set_fiscal_ops


@tagged("post_install", "-at_install")
class InvoicingPickingTest(TestBrPickingInvoicingCommon):
    """Test invoicing picking"""

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # Pickings used only by the tests of this class (the BR common only
        # creates companies/partners/Fiscal Operations): this way the classes
        # that inherit that common without using these Pickings do not pay for
        # their creation. (`create_picking_br_company` is a classmethod, see
        # the comment in the common)
        # Out Picking - company_1_data main test company
        cls.picking_out_br_1 = cls.create_picking_br_company(cls.env.company)
        cls.picking_out_br_2 = cls.create_picking_br_company(cls.env.company)
        cls.picking_out_br_3 = cls.create_picking_br_company(
            cls.env.company, delivery_address=True
        )
        cls.picking_out_br_4 = cls.create_picking_br_company(cls.env.company)
        cls.picking_out_br_5 = cls.create_picking_br_company(
            cls.env.company, delivery_address=True
        )
        cls.picking_out_br_6 = cls.create_picking_br_company(cls.env.company)

    def test_01_invoicing_picking(self):
        """Test Invoicing Picking"""
        picking = self.picking_out_br_1
        self.picking_move_state(picking)
        self.invoice_pickings(picking)
        picking_devolution = self.run_picking_devolution(picking)
        self.invoice_pickings(picking_devolution)

    def test_02_picking_invoicing_by_product2(self):
        """
        Test the invoice generation grouped by partner/product with 2
        picking and 3 moves per picking.
        We use same partner for 2 picking so we should have 1 invoice with 3
        lines (and qty 2)
        :return:
        """
        nb_invoice_before = self.env["account.move"].search_count([])
        picking_1 = self.picking_out_br_1
        self.picking_move_state(picking_1)
        picking_2 = self.picking_out_br_2
        self.picking_move_state(picking_2)
        invoice = self.invoice_pickings(picking_1 | picking_2)
        self.assertEqual(len(invoice), 1)
        for inv_line in invoice.invoice_line_ids:
            # qty = 4 because 2 for each stock.move
            self.assertEqual(inv_line.quantity, 4)

        # Now test behaviour if the invoice is delete
        invoice.unlink()
        pickings = picking_1 | picking_2
        for picking in pickings:
            self.assertEqual(picking.invoice_state, "2binvoiced")
        nb_invoice_after = self.env["account.move"].search_count([])
        # Should be equals because we delete the invoice
        self.assertEqual(nb_invoice_before, nb_invoice_after)

    def test_03_picking_invoicing_by_product3(self):
        """
        Test the invoice generation grouped by partner/product with 2
        picking and 3 moves per picking, but 1 picking are the one
        address of the other partner so we should have 2 invoicies
        with 3 lines (and qty 2)
        :return:
        """
        picking_1 = self.picking_out_br_3
        self.picking_move_state(picking_1)
        picking_2 = self.picking_out_br_4
        self.picking_move_state(picking_2)
        invoicies = create_with_form_inv_onshipping(self.env, picking_1 | picking_2)
        self.assertEqual(len(invoicies), 2)
        self.assertEqual(picking_1.invoice_state, "invoiced")
        self.assertEqual(picking_2.invoice_state, "invoiced")
        invoice_pick_1 = invoicies.filtered(
            lambda t: t.partner_shipping_id == picking_1.partner_id
        )
        #  In this case it is bringing the same Partner despite being an
        #  address of another main partner: the `address_get` called by
        #  get_invoice_partner ignores the children with `is_company` (the
        #  `company_type` is an interface field, see the core) and, when it
        #  does not find the `invoice` type, falls back to `contact`, which is
        #  the main Partner. For the Delivery Address different from the
        #  Invoicing one to work, the res.partner of the Invoicing Address
        #  needs `is_company` False (company_type Person).
        #  TODO: should the BR localization override the address_get method
        #   to ignore `is_company`?
        self.assertEqual(invoice_pick_1.partner_shipping_id, picking_1.partner_id)
        self.assertIn(invoice_pick_1, picking_1.invoice_ids)
        self.assertIn(picking_1, invoice_pick_1.picking_ids)

        invoice_pick_2 = invoicies.filtered(
            lambda t: t.partner_shipping_id == picking_2.partner_id
        )
        self.assertIn(invoice_pick_2, picking_2.invoice_ids)
        self.assertIn(picking_2, invoice_pick_2.picking_ids)

        # Not grouping products with different Operation Fiscal Line
        self.assertEqual(len(invoice_pick_1.invoice_line_ids), 3)
        # The line `tax_ids` is not checked here: `company_1_data` is created
        # with `generic_coa` and does not load the plan taxes
        # (`load_fiscal_taxes`), so the field is always empty -- see
        # `check_br_invoice_created` in the common and test_05 (Lucro
        # Presumido).

        invoice_pick_1.unlink()
        invoice_pick_2.unlink()
        pickings = picking_1 | picking_2
        for picking in pickings:
            self.assertEqual(picking.invoice_state, "2binvoiced")
        # Check that invoices for our pickings were deleted
        remaining_invoices = self.env["account.move"].search(
            [("id", "in", [invoice_pick_1.id, invoice_pick_2.id])]
        )
        self.assertFalse(remaining_invoices, "Invoices should be deleted")

        # Case where, because the Invoicing Address partner has company_type
        # Person, address_get returns that partner and allows this case of
        # Delivery Address different from Invoicing
        # TODO: evaluate whether the localization should override the
        #  address_get method to ignore `is_company`?

        # Case where the Partner has the Delivery Address defined with
        # company_type person, one Picking is created with the Delivery
        # Address and another with the Main Address; today 2 Invoices are
        # created, both with the Main Address as partner and the Delivery
        # Address as partner_shipping_id
        # TODO: In this case should the Pickings be grouped and only one
        #  Invoice created?
        #  Should the Picking defined with a partner different from the
        #  delivery Address (contact with the Type field set as delivery)
        #  create the Invoice with the same partner as the Picking?
        #  This happens because the _get_picking_key method considers the
        #  picking partner:
        #  https://github.com/OCA/account-invoicing/blob/18.0/
        #  stock_picking_invoicing/wizards/stock_invoice_onshipping.py#L302
        #  it is necessary to evaluate whether it should be changed in the
        #  localization or even in the stock_picking_invoicing module
        picking_3 = self.picking_out_br_5
        self.picking_move_state(picking_3)
        picking_4 = self.picking_out_br_6
        self.picking_move_state(picking_4)
        invoices = create_with_form_inv_onshipping(self.env, picking_3 | picking_4)
        self.assertEqual(len(invoices), 2)
        self.assertEqual(picking_3.invoice_state, "invoiced")
        self.assertEqual(picking_4.invoice_state, "invoiced")
        # Case of Invoicing Address different from Delivery
        self.assertIn(picking_3.invoice_ids, invoices)
        self.assertIn(picking_4.invoice_ids, invoices)

    def test_04_picking_split(self):
        """Test Picking Split created with Fiscal Values."""
        picking = self.picking_out_br_2
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            # Force Split
            move.quantity = 1

        # Return Wizard
        backorder = create_with_form_pck_backorder(self.env, picking)
        self.assertEqual(backorder.invoice_state, "2binvoiced")
        self.assertTrue(backorder.fiscal_operation_id)

        for line in backorder.move_ids:
            self.assertTrue(line.fiscal_operation_id)
            self.assertTrue(line.fiscal_operation_line_id)
            self.assertEqual(line.invoice_state, "2binvoiced")
            self.assertTrue(line.fiscal_tax_ids, "Taxes in Split Picking are missing.")

        self.picking_move_state(backorder)

    def test_05_invoicing_picking_lucro_presumido(self):
        """Test Invoicing Picking - Lucro Presumido"""
        company_lp = self.create_empresa_lucro_presumido()
        self._change_user_company(company_lp)
        # The Lucro Presumido company is created by
        # `create_empresa_lucro_presumido` -> `create_and_configure_br_company`,
        # which loads the br_oca plan accounting taxes
        # (`load_fiscal_taxes` + the tax.definition onchanges). Only in the
        # fixture LP/SN companies is `tax_ids` filled -- it is HERE that the
        # Fiscal Tax -> Accounting Tax mapping is checked (in the Move after
        # `picking_move_state` and in the Invoice line), because
        # `check_br_invoice_created` can not do it in `company_1_data` (it
        # uses `generic_coa`, see the comment in tests/common.py).
        #
        # `deductible_taxes` is company_dependent and, in this company, changes
        # `tax_ids`: on, the Deductible Taxes enter the mapping; off, they do
        # not. Both directions are checked in separate Pickings because the
        # Move `_compute_tax_ids` does NOT depend on the flag -- each Picking
        # is created after setting the flag on the Fiscal Operation.
        fiscal_ops = self.op_simples_remessa | self.op_bonificacao
        fiscal_ops.with_company(company_lp).write({"deductible_taxes": True})
        picking_deductible_taxes = self.create_picking_br_company(company_lp)
        self.assertTrue(
            picking_deductible_taxes.move_ids.tax_ids.filtered("deductible"),
            "Deductible Taxes should be mapped when the Fiscal Operation has "
            "them on.",
        )

        fiscal_ops.with_company(company_lp).write({"deductible_taxes": False})
        picking = self.create_picking_br_company(company_lp)
        self.assertFalse(
            picking.move_ids.tax_ids.filtered("deductible"),
            "Deductible Taxes should not be mapped when the Fiscal Operation "
            "has them off.",
        )
        self.picking_move_state(picking)
        # Check the Price Values because this is used in the Stock Valuation,
        # the core method is called by the Validate button
        for line in picking.move_ids:
            self.assertTrue(line.tax_ids, "Error to map Sale Tax in move.")
            # The fiscal_price field must mirror price_unit; despite the
            # onchange filling it without the compute on the field, it brings
            # the lst_price value and fails the test below
            self.assertEqual(line.fiscal_price, line.price_unit)
            # Test _get_price_unit_invoice for the case where the Product
            # Standard Price and the informed Unit Price are Zero
            line.product_id.standard_price = 0.0
            line.price_unit = 0.0

        invoices = self.invoice_pickings(picking)
        # The `tax_ids` mapped in the Move reaches the Invoice line (which
        # `check_br_invoice_created` can only check in this company) and the
        # Deductible Tax can not appear with the flag off.
        for line in invoices.invoice_line_ids.filtered(
            lambda ln: ln.display_type == "product"
        ):
            self.assertTrue(line.tax_ids, "Error to map Sale Tax in invoice.line.")
            self.assertFalse(
                line.tax_ids.filtered("deductible"),
                "Deductible Taxes should not reach the Invoice Line.",
            )
        self.run_picking_devolution(picking)

    def test_06_fields_freight_insurance_other_costs(self):
        """Test fields Freight, Insurance and Other Costs when
        defined or By Line or By Total in Stock Picking.
        """
        picking = self.picking_out_br_1
        # By default the fields definition is By Line
        picking.company_id.delivery_costs = "line"
        # Test setting the values By Line
        for line in picking.move_ids:
            line.price_unit = 100.0
            line.freight_value = 10.0
            line.insurance_value = 10.0
            line.other_value = 10.0
            line.quantity = line.product_uom_qty

        self.picking_move_state(picking)
        self.assertEqual(
            picking.amount_freight_value,
            30.0,
            "Unexpected value for the field Amount Freight in Stock Picking.",
        )
        self.assertEqual(
            picking.amount_insurance_value,
            30.0,
            "Unexpected value for the field Amount Insurance in Stock Picking.",
        )
        self.assertEqual(
            picking.amount_other_value,
            30.0,
            "Unexpected value for the field Amount Other in Stock Picking.",
        )

        # Test setting the values By Total
        # By default the fields definition is By Line
        picking.company_id.delivery_costs = "total"

        # Case where the Line Fields have a value
        picking.amount_freight_value = 9.0
        picking.amount_insurance_value = 9.0
        picking.amount_other_value = 9.0

        for line in picking.move_ids:
            self.assertEqual(
                line.freight_value,
                3.0,
                "Unexpected value for the field Freight in Move line.",
            )
            self.assertEqual(
                line.insurance_value,
                3.0,
                "Unexpected value for the field Insurance in Move line.",
            )
            self.assertEqual(
                line.other_value,
                3.0,
                "Unexpected value for the field Other Values in Move line.",
            )

        # Case where the Line Fields have no value
        for line in picking.move_ids:
            line.price_unit = 100.0
            line.freight_value = 0.0
            line.insurance_value = 0.0
            line.other_value = 0.0

        picking.company_id.delivery_costs = "total"

        picking.amount_freight_value = 30.0
        picking.amount_insurance_value = 30.0
        picking.amount_other_value = 30.0

        for line in picking.move_ids:
            self.assertEqual(
                line.freight_value,
                10.0,
                "Unexpected value for the field Amount Freight in Stock Picking.",
            )
            self.assertEqual(
                line.insurance_value,
                10.0,
                "Unexpected value for the field Insurance in Move line.",
            )
            self.assertEqual(
                line.other_value,
                10.0,
                "Unexpected value for the field Other Values in Move line.",
            )

        invoice = create_with_form_inv_onshipping(self.env, picking)
        # Confirm Invoice
        invoice.action_post()
        self.assertEqual(invoice.state, "posted", "Invoice should be in state Posted")
        self.assertTrue(
            invoice.fiscal_document_id,
            "Freight, Insurance and Other Costs case should has Fiscal Document.",
        )

    def test_07_compatible_with_international_case(self):
        """
        Test of compatible with international case, create Invoice but not for Brazil.
        """
        picking = self.picking_out_1
        picking.set_to_be_invoiced()
        # set_to_be_invoiced gives the picking, and so its moves, the default
        # operation: the international case has none on both.
        picking.fiscal_operation_id = False
        picking.move_ids.fiscal_operation_id = False
        # Force product availability
        for move in picking.move_ids:
            # test split
            move.product_uom_qty = 2
            move.quantity = 1
        # Return Wizard
        backorder = create_with_form_pck_backorder(self.env, picking)
        self.assertEqual(backorder.invoice_state, "2binvoiced")
        self.assertFalse(backorder.fiscal_operation_id)

        for line in backorder.move_ids:
            self.assertFalse(line.fiscal_operation_id)
            self.assertFalse(line.fiscal_operation_line_id)
            self.assertEqual(line.invoice_state, "2binvoiced")

        self.picking_move_state(backorder)
        # Switch to picking company for invoice creation
        self._change_user_company(picking.company_id)
        invoice = create_with_form_inv_onshipping(self.env, picking)
        # Confirm Invoice
        invoice.action_post()
        self.assertEqual(invoice.state, "posted", "Invoice should be in state Posted")
        # Check Invoice Type
        self.assertEqual(
            invoice.move_type, "out_invoice", "Invoice Type should be Out Invoice"
        )
        # International case should not have an associated Fiscal Document
        self.assertFalse(
            invoice.fiscal_document_id,
            "International case should not has Fiscal Document.",
        )

    def test_08_picking_extra_vals_with_form(self):
        """Outgoing Picking validated with the informed fiscal values.
        The Stock Move Form must keep the fiscal values informed on the line
        (the `_onchange_product_quantity`) and the Picking is validated
        through the ORM, with the quantity informed by the user.
        """
        # 1) Through the Form: the Form can not lose the line fiscal values
        picking_form = Form(self.picking_out_br_2)
        picking_form.save()
        stock_move_form = Form(self.picking_out_br_2.move_ids[0])
        stock_move_form.product_uom_qty = 10
        # Test the _onchange_product_quantity
        stock_move_form.price_unit = 0.0
        stock_move_form.save()
        # The Form can not lose the line fiscal values
        stock_move = self.picking_out_br_2.move_ids[0]
        self.assertEqual(stock_move.product_uom_qty, 10)
        self.assertTrue(stock_move.fiscal_operation_id, "Missing Fiscal Operation.")

        # 2) Through the ORM: the Picking is validated with the informed
        # fiscal values
        picking = self.picking_out_br_2
        for line in picking.move_ids:
            # Force Split
            line.quantity = 10

        picking.button_validate()
        # The Picking is validated with the fiscal values informed in the Form
        self.assertEqual(picking.state, "done", "Change state fail.")
        self.assertEqual(picking.invoice_state, "2binvoiced")
        self.assertTrue(
            picking.fiscal_operation_id, "Missing Fiscal Operation in Picking."
        )
        for line in picking.move_ids:
            self.assertTrue(line.fiscal_operation_id, "Missing Fiscal Operation.")
            self.assertTrue(
                line.fiscal_tax_ids, "Taxes in Validated Picking are missing."
            )

    def test_09_simples_nacional(self):
        """Test case of Simples Nacional"""
        company_sn = self.create_empresa_simples_nacional()
        self._change_user_company(company_sn)
        picking = self.create_picking_br_company(company_sn)
        for line in picking.move_ids:
            # Test _get_price_unit
            line.price_unit = 0.0
        self.picking_move_state(picking)
        invoice = create_with_form_inv_onshipping(self.env, picking)
        invoice.action_post()
        self.assertEqual(invoice.state, "posted", "Invoice should be in state Posted")
        self.assertTrue(
            invoice.fiscal_document_id,
            "Simples Nacional case should has Fiscal Document.",
        )

    def test_10_generate_document_number(self):
        """The Fiscal Document Number can be generated at 3 moments.
        The Picking Type `pre_generate_fiscal_document_number` field decides
        when the Number is generated: "pack" (when putting the Picking in a
        pack), "validate" (on the Picking validation) or "invoice_wizard"
        (only by the invoicing Wizard). In the three cases the Picking Number
        is the same as the Fiscal Document of the created Invoice.
        """
        # 1) "pack": Number generated when putting the Picking in a pack
        picking = self.picking_out_br_1
        picking.picking_type_id.pre_generate_fiscal_document_number = "pack"
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
        picking.action_put_in_pack()
        picking.button_validate()
        picking.set_to_be_invoiced()
        self.assertTrue(picking.document_number)

        invoice = self.invoice_pickings(picking)

        self.assertEqual(picking.document_number, invoice.document_number)
        self.assertEqual(
            picking.document_number, invoice.fiscal_document_id.document_number
        )

        # 2) "validate": Number generated by the Picking button_validate
        picking = self.create_picking_br_company(self.env.company)
        picking.picking_type_id.pre_generate_fiscal_document_number = "validate"

        self.picking_move_state(picking)
        picking.set_to_be_invoiced()
        self.assertTrue(picking.document_number)

        invoice = self.invoice_pickings(picking)

        self.assertEqual(picking.document_number, invoice.document_number)
        self.assertEqual(
            picking.document_number, invoice.fiscal_document_id.document_number
        )

        # Calling the generator again must not generate a new number
        document_serie = picking.document_serie
        document_number = picking.document_number
        picking._generate_document_number()
        self.assertEqual(picking.document_serie, document_serie)
        self.assertEqual(picking.document_number, document_number)

        # 3) "invoice_wizard": only handled in the Wizard
        #    _pre_generate_document_number, different from "validate" which is
        #    handled in the Picking button_validate, so the Number does NOT
        #    exist before the Wizard
        picking = self.create_picking_br_company(self.env.company)
        picking.picking_type_id.pre_generate_fiscal_document_number = "invoice_wizard"

        self.picking_move_state(picking)
        self.assertFalse(
            picking.document_number,
            "Document Number should be generated only by the Wizard.",
        )
        picking.set_to_be_invoiced()
        invoice = self.invoice_pickings(picking)
        self.assertTrue(
            picking.document_number,
            "Document Number was not generated by the Wizard.",
        )
        self.assertEqual(picking.document_number, invoice.document_number)
        self.assertEqual(
            picking.document_number, invoice.fiscal_document_id.document_number
        )

    def test_11_onchange_invoice_state_and_get_price_unit(self):
        """Onchange of the default Fiscal Operation and the Picking
        `_get_price_unit`.
        The `_onchange_invoice_state` onchange informs the Company/Picking Type
        default Fiscal Operation when the Picking has none and
        `_get_price_unit` must respect the core contract (dict per Stock Lot)
        and use the Cost Price in the Outgoing Fiscal Operations.
        """
        picking = self.picking_out_br_1

        # 1) Invoice State onchange must inform the default Fiscal Operation
        picking.fiscal_operation_id = False
        picking.picking_type_id.fiscal_operation_id = False
        self.company_test.stock_out_fiscal_operation_id = self.op_simples_remessa

        picking._onchange_invoice_state()
        self.assertEqual(picking.fiscal_operation_id, self.op_simples_remessa)

        # 2) _get_price_unit: the Onchange above leaves the Outgoing Fiscal
        #    Operation informed in the Picking
        self.picking_move_state(picking)
        move = picking.move_ids[0]

        # Brazilian Outgoing case: the value is the Cost Price
        self.assertEqual(
            move._get_price_unit(),
            {self.env["stock.lot"]: move.product_id.standard_price},
        )

        # Without Fiscal Operation (international case) the result is the core
        # one
        move.fiscal_operation_id = False
        self.assertIsInstance(move._get_price_unit(), dict)

    def test_12_picking_in_br_invoicing_price_cases(self):
        """Price of the Incoming Invoice (in_invoice) created from the Picking.
        Without a value informed in the Stock Move the price must come from the
        super method (Seller/Cost Price) and not be 0; with a value informed
        by the user, the informed value has priority.
        """
        # The Incoming Fiscal Operation needs a Purchase Journal for the
        # creation of the incoming document (in_invoice) -- the same Journal
        # serves both cases
        create_br_journal_and_set_fiscal_ops(
            self.env,
            self.company_test,
            self.op_entrada_remessa,
            journal_type="purchase",
        )

        # 1) Price not informed in the Stock Move
        picking = self.create_picking_br_company(self.company_test, code="incoming")
        self.picking_move_state(picking)

        for line in picking.move_ids:
            # Price not informed in the Stock Move and without supplier taxes
            # so the expected value is exact
            line.product_id.standard_price = 100.0
            line.product_id.supplier_taxes_id = False
            line.price_unit = 0.0

        invoice = self.invoice_pickings(picking)
        self.assertEqual(invoice.move_type, "in_invoice")
        for line in invoice.invoice_line_ids:
            self.assertEqual(
                100.0,
                line.price_unit,
                "Supplier Invoice should get the price from the super method,"
                " not 0.",
            )
            # fiscal_price must mirror the Invoice line price_unit (calculated
            # by the l10n_br_fiscal _compute_fiscal_price)
            self.assertEqual(
                line.fiscal_price,
                line.price_unit / (line.product_id.uot_factor or 1.0),
                "fiscal_price must mirror the Invoice Line price_unit.",
            )

        # 2) Value informed by the user has priority in the Incoming
        picking = self.create_picking_br_company(self.company_test, code="incoming")
        self.picking_move_state(picking)

        for line in picking.move_ids:
            # The informed Price has priority over the Cost Price
            line.product_id.standard_price = 50.0
            line.price_unit = 100.0

        invoice = self.invoice_pickings(picking)
        self.assertEqual(invoice.move_type, "in_invoice")
        for line in invoice.invoice_line_ids:
            self.assertEqual(100.0, line.price_unit)

    def test_13_picking_in_br_invoicing_in_refund(self):
        """`in_refund` with a value informed in the Stock Move has priority.
        The other cases of the method are covered end to end: in_invoice
        without an informed value (test_12) and in_refund without an informed
        value (test_14).
        """
        picking = self.create_picking_br_company(self.company_test, code="incoming")
        move = picking.move_ids
        # Guarantees the Brazilian case, which is characterized by the Fiscal
        # Operation
        move.fiscal_operation_id = self.op_entrada_remessa
        move.product_id.standard_price = 100.0
        move.price_unit = 150.0
        self.assertEqual(
            150.0,
            move._get_price_unit_invoice("in_refund", picking.partner_id),
        )

    def test_14_picking_in_br_return_invoicing(self):
        """Incoming Picking Return -- out op + in_refund.
        The Return of an Incoming receives the return Fiscal Operation
        (Simples Remessa, out type) and is invoiced as in_refund (purchase
        document), which is why the involved Fiscal Operations need a Purchase
        Journal.
        """
        create_br_journal_and_set_fiscal_ops(
            self.env,
            self.company_test,
            self.op_entrada_remessa | self.op_simples_remessa,
            journal_type="purchase",
        )
        picking = self.create_picking_br_company(self.company_test, code="incoming")
        self.picking_move_state(picking)
        for line in picking.move_ids:
            line.product_id.standard_price = 100.0
            line.product_id.supplier_taxes_id = False
            line.price_unit = 0.0

        invoice = self.invoice_pickings(picking)
        self.assertEqual(invoice.move_type, "in_invoice")

        picking_devolution = self.run_picking_devolution(picking)
        self.assertEqual(
            picking_devolution.fiscal_operation_id,
            self.op_simples_remessa,
            "The return Picking must get the return Fiscal Operation.",
        )
        for line in picking_devolution.move_ids:
            line.price_unit = 0.0

        invoice_devolution = create_with_form_inv_onshipping(
            self.env, picking_devolution
        )
        self.assertEqual(invoice_devolution.move_type, "in_refund")
        for line in invoice_devolution.invoice_line_ids:
            self.assertEqual(
                100.0,
                line.price_unit,
                "Supplier Refund should get the price from the super method, not 0.",
            )
            # fiscal_price must mirror the Invoice line price_unit (calculated
            # by the l10n_br_fiscal _compute_fiscal_price)
            self.assertEqual(
                line.fiscal_price,
                line.price_unit / (line.product_id.uot_factor or 1.0),
                "fiscal_price must mirror the Invoice Line price_unit.",
            )

    def test_15_invoicing_without_fiscal_operation_journal(self):
        """Fiscal Operation without Journal and without return Fiscal
        Operation.
        It is the Fiscal Operation Journal that defines the Invoice Journal
        (see the Wizard `_get_journal`) and the return Fiscal Operation that
        the return Wizard uses (see `_prepare_picking_default_values`):
        without them the Wizard must warn the user.
        """
        picking = self.picking_out_br_1
        self.picking_move_state(picking)
        picking.set_to_be_invoiced()

        # 1) Fiscal Operation without Journal
        journal = picking.fiscal_operation_id.journal_id
        picking.fiscal_operation_id.journal_id = False

        env = self.env(
            context={
                **self.env.context,
                "default_fiscal_operation_journal": True,
            }
        )
        with self.assertRaises(UserError):
            create_with_form_inv_onshipping(env, picking)
        # The Journal is returned to the Fiscal Operation: block 2 uses the
        # SAME Outgoing Fiscal Operation
        picking.fiscal_operation_id.journal_id = journal

        # 2) Fiscal Operation without return Fiscal Operation
        picking.fiscal_operation_id.return_fiscal_operation_id = False

        with self.assertRaises(UserError):
            create_with_form_return_picking(self.env, picking)

    def test_16_invoicing_picking_with_invoice_address(self):
        """Picking whose partner has its own Invoicing Address.
        The Invoice is NOT created with the Picking partner: the partner used
        is the Invoicing Address (`_get_partner_to_invoice`, see the comment in
        `check_br_invoice_created`), the Picking partner goes to the Invoice
        `partner_shipping_id` and the Fiscal Document receives the Invoicing
        Address (`_get_fiscal_partner`).
        """
        invoice_address = self.partner_br_stock_1_delivery_address
        invoice_address.type = "invoice"

        picking = self.create_picking_br_company(self.env.company)
        self.picking_move_state(picking)
        # The Picking partner is the main one, the Invoicing Address is
        # resolved by the wizard at the moment the Invoice is created
        self.assertEqual(picking.partner_id, self.partner_br_stock_1)
        self.assertEqual(picking._get_partner_to_invoice(), invoice_address.id)

        # Here the common `invoice_pickings`/`check_br_invoice_created` can NOT
        # be used: its partner assertion assumes a partner without an
        # Invoicing Address different from the main one
        invoice = create_with_form_inv_onshipping(self.env, picking)

        self.assertEqual(invoice.partner_id, invoice_address)
        self.assertNotEqual(invoice.partner_id, picking.partner_id)
        # The Picking partner is the Invoice Delivery Address
        self.assertEqual(invoice.partner_shipping_id, picking.partner_id)
        # The Fiscal Document also keeps the Invoicing Address
        self.assertEqual(invoice.fiscal_document_id.partner_id, invoice_address)

    def test_17_move_inherits_picking_fiscal_operation(self):
        """A move created in, or attached to, a picking with a fiscal operation
        takes that operation; the operation line comes from the regular compute."""
        picking = self.picking_out_br_1
        self.assertTrue(picking.fiscal_operation_id)
        template = picking.move_ids[0]
        vals = {
            "name": template.product_id.name,
            "product_id": template.product_id.id,
            "product_uom": template.product_uom.id,
            "product_uom_qty": 1,
            "location_id": picking.location_id.id,
            "location_dest_id": picking.location_dest_id.id,
            "company_id": picking.company_id.id,
        }
        created_in_picking = self.env["stock.move"].create(
            dict(vals, picking_id=picking.id)
        )
        self.assertEqual(
            created_in_picking.fiscal_operation_id, picking.fiscal_operation_id
        )
        self.assertEqual(
            created_in_picking.fiscal_operation_line_id,
            picking.fiscal_operation_id.line_definition(
                company=created_in_picking.company_id,
                partner=created_in_picking.partner_id,
                product=created_in_picking.product_id,
            ),
        )
        attached_later = self.env["stock.move"].create(vals)
        self.assertFalse(attached_later.fiscal_operation_id)
        attached_later.picking_id = picking
        self.assertEqual(
            attached_later.fiscal_operation_id, picking.fiscal_operation_id
        )
        # An operation given on the move is kept, also when the picking
        # changes to another operation.
        other_operation = self.env.ref("l10n_br_fiscal.fo_bonificacao")
        self.assertNotEqual(other_operation, picking.fiscal_operation_id)
        own_operation = self.env["stock.move"].create(
            dict(vals, picking_id=picking.id, fiscal_operation_id=other_operation.id)
        )
        self.assertEqual(own_operation.fiscal_operation_id, other_operation)
        operation = picking.fiscal_operation_id
        picking.fiscal_operation_id = other_operation
        self.assertEqual(created_in_picking.fiscal_operation_id, operation)
        # A picking without operation does not change its moves.
        picking.fiscal_operation_id = False
        self.assertEqual(created_in_picking.fiscal_operation_id, operation)
        # A move created before the picking got its operation gets it later.
        without_operation = self.env["stock.move"].create(
            dict(vals, picking_id=picking.id)
        )
        self.assertFalse(without_operation.fiscal_operation_id)
        picking.fiscal_operation_id = operation
        self.assertEqual(without_operation.fiscal_operation_id, operation)
        # An empty operation in the values (_prepare_br_fiscal_dict of a move
        # without operation) does not block the one of the picking.
        empty_operation = self.env["stock.move"].create(
            dict(vals, picking_id=picking.id, fiscal_operation_id=False)
        )
        self.assertEqual(empty_operation.fiscal_operation_id, operation)

    def test_copy_keeps_the_operation_of_the_moves(self):
        """A copied move keeps its own operation, also in a copy of a picking
        with moves of different operations."""
        self._change_user_company(self.env.ref("base.main_company"))
        picking = self.env.ref("l10n_br_stock_account.main_company-picking_2")
        operation = picking.fiscal_operation_id
        other_operation = self.env.ref("l10n_br_fiscal.fo_bonificacao")
        self.assertNotEqual(other_operation, operation)
        template = picking.move_ids[0]
        own_operation = template.copy(
            {"picking_id": picking.id, "fiscal_operation_id": other_operation.id}
        )
        self.assertEqual(own_operation.fiscal_operation_id, other_operation)
        self.assertEqual(own_operation.copy().fiscal_operation_id, other_operation)
        new_picking = picking.copy()
        self.assertEqual(new_picking.fiscal_operation_id, operation)
        self.assertEqual(
            sorted(new_picking.move_ids.mapped("fiscal_operation_id.id")),
            sorted(picking.move_ids.mapped("fiscal_operation_id.id")),
        )
        self.assertIn(other_operation, new_picking.move_ids.fiscal_operation_id)

    def test_18_deductible_taxes_false(self):
        """Test Invoicing Picking when Deductible Taxes are False"""
        picking = self.picking_out_br_1
        picking.fiscal_operation_id.deductible_taxes = False
        self.picking_move_state(picking)
        self.invoice_pickings(picking)
        self.op_simples_remessa.deductible_taxes = False
        picking_devolution = self.run_picking_devolution(picking)
        self.invoice_pickings(picking_devolution)

    def test_19_invoice_line_amounts_follow_invoice_price(self):
        """A move without price is invoiced at the cost price: the amounts and
        taxes of the invoice line follow that price, not the move ones."""
        # The Company is created here, as in test_05: the Pickings are no
        # longer created in the common `setUpClass` (see the comment there).
        company_lp = self.create_empresa_lucro_presumido()
        self._change_user_company(company_lp)
        picking = self.create_picking_br_company(company_lp)
        self.picking_move_state(picking)
        move = picking.move_ids[0]
        move.product_id.with_company(company_lp).standard_price = 50.0
        move.price_unit = 0.0
        invoice = create_with_form_inv_onshipping(self.env, picking)
        line = invoice.invoice_line_ids.filtered(
            lambda ln: (
                ln.product_id == move.product_id
                and ln.fiscal_operation_line_id == move.fiscal_operation_line_id
            )
        )
        self.assertEqual(line.price_unit, 50.0)
        self.assertAlmostEqual(line.price_gross, 50.0 * line.quantity, 2)
        self.assertTrue(line.icms_base)

    def test_20_return_move_tax_classification(self):
        """The return move takes the tax classification of the return
        operation line, not the one copied from the original move."""
        picking = self.picking_out_br_1
        classification = self.env.ref("l10n_br_fiscal.tax_classification_410002")
        return_ops = picking.move_ids.fiscal_operation_id.return_fiscal_operation_id
        return_ops.line_ids.tax_classification_id = classification
        self.picking_move_state(picking)
        self.assertNotIn(classification, picking.move_ids.tax_classification_id)

        picking_devolution = self.run_picking_devolution(picking)
        for move in picking_devolution.move_ids:
            self.assertEqual(move.tax_classification_id, classification)
