# @ 2019 Akretion - www.akretion.com.br -
#   Magno Costa <magno.costa@akretion.com.br>
#   Renato Lima <renato.lima@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo.tests import Form

from odoo.addons.l10n_br_stock_account.tests.common import TestBrPickingInvoicingCommon


class L10nBrPurchaseStockBase(TestBrPickingInvoicingCommon):
    def test_grouping_pickings(self):
        """
        Test the invoice generation grouped by partner/product with 2
        picking and 2 moves per picking.
        """
        purchase_1 = self.env.ref("l10n_br_purchase_stock.main_po_only_products_1")
        purchase_1.button_confirm()
        picking_1 = purchase_1.picking_ids
        self.assertEqual(
            picking_1.invoice_state, "2binvoiced", "Error to inform Invoice State."
        )

        self.picking_move_state(picking_1)

        self.assertEqual(picking_1.state, "done")

        self.assertEqual(
            purchase_1.invoice_status,
            "to invoice",
            "Error in compute field invoice_status,"
            " before create invoice by Picking.",
        )

        purchase_2 = self.env.ref("l10n_br_purchase_stock.main_po_only_products_2")
        purchase_2.button_confirm()

        picking_2 = purchase_2.picking_ids
        self.picking_move_state(picking_2)

        pickings = picking_1 | picking_2
        invoice = self.create_invoice_wizard(pickings)
        # Fatura Agrupada
        self.assertEqual(len(invoice), 1)
        self.assertEqual(picking_1.invoice_state, "invoiced")
        self.assertEqual(picking_2.invoice_state, "invoiced")

        self.assertIn(invoice, picking_1.invoice_ids)
        self.assertIn(picking_1, invoice.picking_ids)
        self.assertIn(invoice, picking_2.invoice_ids)
        self.assertIn(picking_2, invoice.picking_ids)

        # Validar o price_unit usado
        for inv_line in invoice.invoice_line_ids.filtered(lambda ln: ln.product_id):
            # TODO: A forma de instalação dos modulos feita no CI
            #  falha o browse aqui
            #  l10n_br_stock_account/models/stock_invoice_onshipping.py:105
            #  isso não acontece no caso da empresa de Lucro Presumido
            #  ou quando é feito o teste apenas instalando os modulos
            #  l10n_br_account e em seguida o l10n_br_stock_account
            # self.assertTrue(
            #    inv_line.tax_ids,
            #    "Error to map Purchase Tax in invoice.line.",
            # )
            # Preço usado na Linha da Invoice deve ser o mesmo
            # informado no Pedido de Compra
            self.assertEqual(inv_line.price_unit, inv_line.purchase_line_id.price_unit)
            # Valida presença dos campos principais para o mapeamento Fiscal
            self.assertTrue(inv_line.fiscal_operation_id, "Missing Fiscal Operation.")
            self.assertTrue(
                inv_line.fiscal_operation_line_id, "Missing Fiscal Operation Line."
            )

        # Section Lines
        section_lines = invoice.invoice_line_ids.filtered(
            lambda ln: ln.display_type == "line_section"
        )
        self.assertEqual(len(section_lines), 2)
        # Note Lines
        note_lines = invoice.invoice_line_ids.filtered(
            lambda ln: ln.display_type == "line_note"
        )
        self.assertEqual(len(note_lines), 2)

        if hasattr(invoice, "document_serie"):
            invoice.document_serie = "1"
            invoice.document_number = "123"

        # Confirmando a Fatura
        invoice.action_post()
        self.assertEqual(invoice.state, "posted", "Invoice should be in state Posted")
        # Validar Atualização da Quantidade Faturada
        for line in purchase_1.order_line:
            # Apenas a linha de Produto tem a qtd faturada dobrada
            if line.product_id.type == "product":
                # A quantidade Faturada deve ser igual
                # a Quantidade do Produto
                self.assertEqual(line.product_uom_qty, line.qty_invoiced)

        # Teste de Retorno
        picking_devolution = self.return_picking_wizard(picking_1)
        self.assertEqual(picking_devolution.invoice_state, "2binvoiced")
        self.assertTrue(
            picking_devolution.fiscal_operation_id, "Missing Fiscal Operation."
        )
        for line in picking_devolution.move_ids:
            self.assertEqual(line.invoice_state, "2binvoiced")
            # Valida presença dos campos principais para o mapeamento Fiscal
            self.assertTrue(line.fiscal_operation_id, "Missing Fiscal Operation.")
            self.assertTrue(
                line.fiscal_operation_line_id, "Missing Fiscal Operation Line."
            )
        self.picking_move_state(picking_devolution)
        self.assertEqual(picking_devolution.state, "done", "Change state fail.")

        invoice_devolution = self.create_invoice_wizard(picking_devolution)
        # Confirmando a Fatura
        invoice_devolution.action_post()
        self.assertEqual(
            invoice_devolution.state, "posted", "Invoice should be in state Posted"
        )
        # Validar Atualização da Quantidade Faturada
        for line in purchase_1.order_line:
            # Apenas a linha de Produto tem a qtd faturada dobrada
            if line.product_id.type == "product":
                # A quantidade Faturada deve ser zero devido a Devolução
                self.assertEqual(0.0, line.qty_invoiced)

    def test_purchase_order_lucro_presumido(self):
        """Test Purchase Order for company Lucro Presumido."""

        self._change_user_company(self.env.ref("l10n_br_base.empresa_lucro_presumido"))

        purchase = self.env.ref(
            "l10n_br_purchase_stock.lucro_presumido_po_only_products_1"
        )
        purchase.button_confirm()
        picking = purchase.picking_ids

        picking.set_to_be_invoiced()
        # Testa o caso onde o valor no Picking é diferente do Pedido
        # TODO: Validar quando esse caso pode ocorrer para saber
        #  se é necessário manter ou não o código no stock_move.py
        for move in picking.move_ids_without_package:
            move.price_unit = 123.0
        self.assertEqual(
            picking.invoice_state, "2binvoiced", "Error to inform Invoice State."
        )

        self.picking_move_state(picking)
        self.assertEqual(picking.state, "done")

        self.assertEqual(
            purchase.invoice_status,
            "to invoice",
            "Error in compute field invoice_status,"
            " before create invoice by Picking.",
        )

        invoice = self.create_invoice_wizard(picking)

        # Validar o price_unit usado
        for inv_line in invoice.invoice_line_ids.filtered(lambda ln: ln.product_id):
            # TODO: A forma de instalação dos modulos feita no CI
            #  falha o browse aqui
            #  l10n_br_stock_account/models/stock_invoice_onshipping.py:105
            #  isso não acontece no caso da empresa de Lucro Presumido
            #  ou quando é feito o teste apenas instalando os modulos
            #  l10n_br_account e em seguida o l10n_br_stock_account
            self.assertTrue(
                inv_line.tax_ids,
                "Error to map Purchase Tax in invoice.line.",
            )
            # Preço usado na Linha da Invoice deve ser o mesmo
            # informado no Pedido de Compra
            # TODO: Por algum motivo o Preço da Linha do Pedido de Compra fica
            #  diferente da Linha da Fatura, mas somente no caso da empresa
            #  Lucro Presumido
            # File "/odoo/external-src/l10n-brazil-MIG-l10n_br_purchase_stock/
            # l10n_br_purchase_stock/tests/test_l10n_br_purchase_stock.py",
            # line 263, in test_purchase_order_lucro_presumido
            #     self.assertEqual(inv_line.price_unit,
            #     inv_line.purchase_line_id.price_unit)
            # AssertionError: 82.53 != 100.0
            # self.assertEqual(inv_line.price_unit,
            # inv_line.purchase_line_id.price_unit)
            # Valida presença dos campos principais para o mapeamento Fiscal
            self.assertTrue(inv_line.fiscal_operation_id, "Missing Fiscal Operation.")
            self.assertTrue(
                inv_line.fiscal_operation_line_id, "Missing Fiscal Operation Line."
            )

        if hasattr(invoice, "document_serie"):
            invoice.document_serie = "1"
            invoice.document_number = "1234"

        # Confirmando a Fatura
        invoice.action_post()
        self.assertEqual(invoice.state, "posted", "Invoice should be in state Posted")

    def test_button_create_bill_in_view(self):
        """
        Test Field to make Button Create Bill invisible.
        """
        purchase_products = self.env.ref(
            "l10n_br_purchase_stock.main_po_only_products_2"
        )
        # Caso do Pedido de Compra em Rascunho
        self.assertTrue(
            purchase_products.button_create_invoice_invisible,
            "Field to make invisible the Button Create Bill should be"
            " invisible when Purchase Order is not in state Purchase or Done.",
        )
        # Caso somente com Produtos
        purchase_products.button_confirm()
        self.assertTrue(
            purchase_products.button_create_invoice_invisible,
            "Field to make invisible the button Create Bill should be"
            " invisible when Purchase Order has only products.",
        )

        # Caso Somente Serviços
        purchase_only_service = self.env.ref(
            "l10n_br_purchase_stock.main_po_only_service_stock"
        )
        purchase_only_service.button_confirm()
        self.assertFalse(
            purchase_only_service.button_create_invoice_invisible,
            "Field to make invisible the Button Create Bill should be"
            " False when the Purchase Order has only Services.",
        )
        # Caso Serviço e Produto
        purchase_service_product = self.env.ref(
            "l10n_br_purchase_stock.main_po_service_product_stock"
        )
        purchase_service_product.button_confirm()
        self.assertFalse(
            purchase_only_service.button_create_invoice_invisible,
            "Field to make invisible the Button Create Bill should be"
            " False when the Purchase Order has Service and Product.",
        )

    def test_compatible_with_international_case(self):
        """Test of compatible with international case or without Fiscal Operation,
        create Invoice but not for Brazil."""
        po_international = self.env.ref("purchase.purchase_order_2")
        po_international.fiscal_operation_id = False
        po_international.with_context(tracking_disable=True).button_confirm()
        picking = po_international.picking_ids
        # Método onchange_invoice_state acaba trazendo a 'Operação Fiscal Padrão'
        picking.fiscal_operation_id = False
        self.picking_move_state(picking)
        picking.fiscal_operation_id = False
        self.assertEqual(picking.state, "done")
        invoice = self.create_invoice_wizard(picking)
        invoice.action_post()
        for invoice in po_international.invoice_ids:
            # Caso Internacional não deve ter Documento Fiscal associado
            self.assertFalse(
                invoice.fiscal_document_id,
                "International case should not has Fiscal Document.",
            )
        # Teste Retorno
        picking_devolution = self.return_picking_wizard(picking)
        self.picking_move_state(picking_devolution)
        picking_devolution.fiscal_operation_id = False
        invoice_devolution = self.create_invoice_wizard(picking_devolution)
        self.assertFalse(
            invoice_devolution.fiscal_document_id,
            "International case should not has Fiscal Document.",
        )

    def test_purchase_with_partner_to_invoice(self):
        """
        Test Purchase Order with different Partner to Invoice.
        """
        # Caso do Pedido criado com um Partner que possui um Partner to Invoice
        purchase = self.env.ref("l10n_br_purchase.main_company-purchase_2")
        purchase.with_context(tracking_disable=True).button_confirm()
        self.assertEqual(purchase.state, "purchase", "Error to confirm Purchase Order.")

        picking = purchase.picking_ids
        picking.set_to_be_invoiced()
        self.assertEqual(
            picking.invoice_state, "2binvoiced", "Error to inform Invoice State."
        )

        self.picking_move_state(picking)
        self.assertEqual(picking.state, "done")

        self.assertEqual(
            purchase.invoice_status,
            "to invoice",
            "Error in compute field invoice_status,"
            " before create invoice by Picking.",
        )
        invoice = self.create_invoice_wizard(picking)
        invoice.action_post()

        self.assertTrue(
            invoice.fiscal_document_id,
            "Fiscal Document missing for Purchase.",
        )
        partner_invoice = self.env["res.partner"].browse(
            purchase.partner_id.address_get(["invoice"]).get("invoice")
        )
        self.assertEqual(
            invoice.partner_id,
            partner_invoice,
            "The Invoice should be created with the Partner to Invoice",
        )
        self.assertNotEqual(
            invoice.partner_id,
            purchase.partner_id,
            "The Invoice should be created with the Partner to Invoice",
        )
        # TODO: No l10n_br_purchase quando a Fatura é criada pelo
        #  Pedido de Compra, deveria criar a Fatura com o
        #  Endereço de Entrega/partner_shipping_id preenchido com o
        #  Partner do Pedido como ocorre aqui?
        self.assertEqual(
            invoice.partner_shipping_id,
            picking.partner_id,
            "The Invoice should be created with Partner to Shipping.",
        )

        # Caso onde o Pedido é criado com o Partner to Invoice
        purchase_2 = self.env.ref("l10n_br_purchase.main_company-purchase_3")
        purchase_2.with_context(tracking_disable=True).button_confirm()
        self.assertEqual(
            purchase_2.state, "purchase", "Error to confirm Purchase Order."
        )

        picking_2 = purchase_2.picking_ids
        picking_2.set_to_be_invoiced()

        self.picking_move_state(picking_2)
        self.assertEqual(picking.state, "done")
        self.assertEqual(
            picking_2.invoice_state, "2binvoiced", "Error to inform Invoice State."
        )
        self.assertEqual(
            purchase_2.invoice_status,
            "to invoice",
            "Error in compute field invoice_status,"
            " before create invoice by Picking.",
        )

        invoice = self.create_invoice_wizard(picking_2)
        invoice.action_post()

        self.assertEqual(
            invoice.partner_id,
            purchase_2.partner_id,
            "The Partner in Purchase and Invoice should be the same.",
        )
        self.assertEqual(
            invoice.partner_shipping_id,
            picking_2.partner_id,
            "The Invoice should be created with Partner to Shipping.",
        )
        self.assertEqual(
            invoice.partner_shipping_id,
            invoice.partner_id,
            "The Invoice Partner and Partner to Shipping should be the same.",
        )

    def test_purchase_with_partner_to_shipping(self):
        """Test brazilian Purchase Order with Partner to Shipping."""

        # Caso do Pedido criado com o Contato de Entrega/Partner to Delivery
        purchase = self.env.ref("l10n_br_purchase.main_company-purchase_4")
        purchase.with_context(tracking_disable=True).button_confirm()
        self.assertEqual(purchase.state, "purchase", "Error to confirm Purchase Order.")

        picking = purchase.picking_ids
        picking.set_to_be_invoiced()
        self.assertEqual(
            picking.invoice_state, "2binvoiced", "Error to inform Invoice State."
        )
        self.picking_move_state(picking)
        self.assertEqual(picking.state, "done")
        invoice = self.create_invoice_wizard(picking)
        invoice.action_post()

        self.assertTrue(
            invoice.fiscal_document_id,
            "Fiscal Document missing for Purchase.",
        )
        partner_delivery = self.env["res.partner"].browse(
            purchase.partner_id.address_get(["delivery"]).get("delivery")
        )
        self.assertEqual(
            invoice.partner_shipping_id,
            partner_delivery,
            "The Invoice should be created with the Partner to Delivery",
        )
        self.assertNotEqual(
            invoice.partner_id,
            purchase.partner_id,
            "The Invoice should be created with the Partner to Invoice",
        )
        # TODO: No l10n_br_purchase quando a Fatura é criada pelo
        #  Pedido de Compra, deveria criar a Fatura com o
        #  Endereço de Entrega/partner_shipping_id preenchido com o
        #  Partner do Pedido como ocorre aqui?
        self.assertEqual(
            invoice.partner_shipping_id,
            picking.partner_id,
            "The Invoice should be created with Partner to Shipping.",
        )

        # Caso do Pedido com um Partner que tem um contato como endereço de entrega
        purchase_2 = self.env.ref("l10n_br_purchase.main_company-purchase_5")
        purchase_2.with_context(tracking_disable=True).button_confirm()
        self.assertEqual(
            purchase_2.state, "purchase", "Error to confirm Purchase Order."
        )

        picking_2 = purchase_2.picking_ids
        picking_2.set_to_be_invoiced()

        self.assertEqual(
            picking_2.invoice_state, "2binvoiced", "Error to inform Invoice State."
        )

        self.picking_move_state(picking_2)
        self.assertEqual(picking.state, "done")
        self.assertEqual(
            purchase_2.invoice_status,
            "to invoice",
            "Error in compute field invoice_status,"
            " before create invoice by Picking.",
        )

        invoice = self.create_invoice_wizard(picking_2)
        invoice.action_post()

        self.assertEqual(
            invoice.partner_id,
            purchase_2.partner_id,
            "The Partner in Purchase and Invoice should be the same.",
        )
        self.assertEqual(
            invoice.partner_shipping_id,
            picking_2.partner_id,
            "The Invoice should be created with Partner to Shipping.",
        )
        self.assertEqual(
            invoice.partner_shipping_id,
            invoice.partner_id,
            "The Invoice Partner and Partner to Shipping should be the same.",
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

    def _receive_half(self, purchase):
        """Confirm the order and receive half of every line."""
        purchase.button_confirm()
        picking = purchase.picking_ids
        picking.set_to_be_invoiced()
        self._run_picking_onchanges(picking)
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids_without_package:
            self._run_line_onchanges(move)
            move.quantity_done = move.product_uom_qty / 2.0
        self.create_backorder_wizard(picking)
        self.assertEqual(picking.state, "done")
        return picking

    def test_partial_receipt_invoice_from_picking(self):
        """Invoice a partial receipt: taxes must follow the received quantity.

        The values copied from the purchase order line stay on the ordered
        quantity, leaving the fiscal amounts and the journal entry tax lines
        calculated on different quantities, so the entry did not balance.
        """
        self._change_user_company(self.env.ref("l10n_br_base.empresa_lucro_presumido"))
        purchase = self.env.ref(
            "l10n_br_purchase_stock.lucro_presumido_po_only_products_1"
        )
        picking = self._receive_half(purchase)

        invoice = self.create_invoice_wizard(picking)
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

        if hasattr(invoice, "document_serie"):
            invoice.document_serie = "1"
            invoice.document_number = "4321"
        invoice.action_post()
        self.assertEqual(invoice.state, "posted", "Invoice should be in state Posted")

    def test_partial_receipt_bill_from_purchase_order(self):
        """Bill on received quantities: taxes must follow the received one."""
        self._change_user_company(self.env.ref("l10n_br_base.empresa_lucro_presumido"))
        purchase = self.env.ref(
            "l10n_br_purchase_stock.lucro_presumido_po_only_products_1"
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

    def test_form_stock_picking(self):
        """Test Stock Picking with Form"""
        purchase = self.env.ref("l10n_br_purchase_stock.main_po_only_products_1")
        purchase.button_confirm()
        picking = purchase.picking_ids
        self.picking_move_state(picking)
        picking_form = Form(picking)

        # Alterando a OP Fiscal apenas para forçar a diferença
        picking.company_id.stock_in_fiscal_operation_id = False

        # Apesar do metodo onchange retornar uma OP Fiscal padrão,
        # quando existe um Pedido de Venda associado deve usar retornar
        # a mesma OP Fiscal do Pedido.
        picking_form.invoice_state = "none"
        picking_form.invoice_state = "2binvoiced"
        self.assertEqual(purchase.fiscal_operation_id, picking.fiscal_operation_id)
        picking_form.save()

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
