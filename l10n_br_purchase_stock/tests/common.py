# Copyright (C) 2026-Today - Akretion (<http://www.akretion.com>).
# @author Magno Costa <magno.costa@akretion.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo.tests import tagged

from odoo.addons.l10n_br_stock_account.tests.common import (
    TestBrPickingInvoicingCommon,
)
from odoo.addons.l10n_br_stock_account.tests.tools import (
    create_br_journal_and_set_fiscal_ops,
)
from odoo.addons.stock_picking_invoicing.tests.tools import (
    create_with_form_product_product,
)


@tagged("post_install", "-at_install")
class TestBRPurchaseStockPckInvCommon(TestBrPickingInvoicingCommon):
    """Common data for the l10n_br_purchase_stock tests.

    The company, partners and products of `TestBrPickingInvoicingCommon` are
    created by the test itself (none of them comes from the module demo
    data): here there is only the company Purchase configuration, the
    Supplier with the Invoicing/Delivery Contacts and the Purchase Orders
    used by the classes that inherit this common.
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()

        # The Invoice is created by the Picking (in the UI it is the
        # `purchase_invoicing_policy` setting of res.config.settings) and the
        # Purchase Order informs the Fiscal Operation used by default
        cls.company_test.purchase_invoicing_policy = "stock_picking"
        cls.op_compras = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.op_devolucao_compras = cls.op_compras.return_fiscal_operation_id
        cls.company_test.purchase_fiscal_operation_id = cls.op_compras
        # The document created by the Picking is a Purchase one (in_invoice)
        # and so is its Return (in_refund): the Fiscal Operations need a
        # Purchase type Journal (see `create_br_journal_and_set_fiscal_ops`)
        create_br_journal_and_set_fiscal_ops(
            cls.env,
            cls.company_test,
            cls.op_compras | cls.op_devolucao_compras,
            journal_type="purchase",
        )

        # Main Supplier of the Purchase Orders (the Partner of the
        # l10n_br_stock_account common is a Customer, used by the Outgoing
        # Pickings)
        cls.partner_br_supplier = cls._create_br_supplier(
            "Fornecedor 1 - SP - Simples Nacional",
            "11.222.333/0001-81",
            "887.273.429.152",
        )
        # Supplier with its own Invoicing Address and Supplier with a
        # Delivery Contact, used only by the Address tests
        cls.partner_br_supplier_invoice = cls._create_br_supplier(
            "Fornecedor 2 - SP - Endereço Faturamento",
            "44.555.666/0001-81",
            "811.510.100.755",
        )
        cls.partner_br_supplier_invoice_address = cls.env["res.partner"].create(
            {
                "name": "Fornecedor 2 - Endereço Faturamento",
                "legal_name": "Fornecedor 2 - Endereço Faturamento",
                "type": "invoice",
                "parent_id": cls.partner_br_supplier_invoice.id,
                "country_id": cls.env.ref("base.br").id,
                "state_id": cls.env.ref("base.state_br_sp").id,
                "city_id": cls.env.ref("l10n_br_base.city_3550308").id,
                "zip": "04583-120",
                "street_name": "Rua B",
                "street_number": "1",
                "district": "Bela Vista",
            }
        )
        cls.partner_br_supplier_delivery = cls._create_br_supplier(
            "Fornecedor 3 - SP - Endereço Entrega",
            "77.888.999/0002-62",
            "755.338.250.133",
        )
        # Supplier 3 has both Contacts: the Purchase Order is created with
        # the Delivery one and the Invoice with the Invoicing one
        cls.partner_br_supplier_delivery_invoice_address = cls.env[
            "res.partner"
        ].create(
            {
                "name": "Fornecedor 3 - Endereço Faturamento",
                "legal_name": "Fornecedor 3 - Endereço Faturamento",
                "type": "invoice",
                "parent_id": cls.partner_br_supplier_delivery.id,
                "country_id": cls.env.ref("base.br").id,
                "state_id": cls.env.ref("base.state_br_sp").id,
                "city_id": cls.env.ref("l10n_br_base.city_3550308").id,
                "zip": "04583-120",
                "street_name": "Rua D",
                "street_number": "1",
                "district": "Bela Vista",
            }
        )
        cls.partner_br_supplier_delivery_address = cls.env["res.partner"].create(
            {
                "name": "Fornecedor 3 - Endereço Entrega",
                "legal_name": "Fornecedor 3 - Endereço Entrega",
                "type": "delivery",
                "parent_id": cls.partner_br_supplier_delivery.id,
                "country_id": cls.env.ref("base.br").id,
                "state_id": cls.env.ref("base.state_br_sp").id,
                "city_id": cls.env.ref("l10n_br_base.city_3550308").id,
                "zip": "04583-120",
                "street_name": "Rua C",
                "street_number": "1",
                "district": "Bela Vista",
            }
        )
        # Supplier 4 has only a Delivery Contact: the Purchase Order is created
        # with the main Partner, which is kept in the Picking and in the
        # Invoice (there is no Invoicing Contact to switch to)
        cls.partner_br_supplier_delivery_only = cls._create_br_supplier(
            "Fornecedor 4 - SP - Contato de Entrega",
            "99.888.777/0001-00",
            "460.429.771.334",
        )
        cls.partner_br_supplier_delivery_only_address = cls.env["res.partner"].create(
            {
                "name": "Fornecedor 4 - Endereço Entrega",
                "legal_name": "Fornecedor 4 - Endereço Entrega",
                "type": "delivery",
                "parent_id": cls.partner_br_supplier_delivery_only.id,
                "country_id": cls.env.ref("base.br").id,
                "state_id": cls.env.ref("base.state_br_sp").id,
                "city_id": cls.env.ref("l10n_br_base.city_3550308").id,
                "zip": "04583-120",
                "street_name": "Rua E",
                "street_number": "1",
                "district": "Bela Vista",
            }
        )

        # Service Product used by the Create Bill button tests
        cls.product_service = create_with_form_product_product(
            cls.env,
            cls.common_product_values | {"name": "Service", "type": "service"},
        )

        # Purchase Order lines, in the same pattern as the module demo:
        # two product lines, one Section and one Note
        cls.po_line_product_1 = [
            {
                "product_id": cls.product_storable_1,
                "product_qty": 4.0,
                "price_unit": 250.0,
            }
        ]
        cls.po_line_product_2 = [
            {
                "product_id": cls.product_storable_2,
                "product_qty": 2.0,
                "price_unit": 500.0,
            }
        ]
        cls.po_line_product_service = [
            {
                "product_id": cls.product_service,
                "product_qty": 1.0,
                "price_unit": 250.0,
            }
        ]
        cls.po_line_note = [{"name": "This is a Note", "display_type": "line_note"}]
        cls.po_line_section = [
            {"name": "This is a Section", "display_type": "line_section"}
        ]

        cls.po_vals = {
            "partner_id": cls.partner_br_supplier,
            "company_id": cls.company_test,
            "fiscal_operation_id": cls.op_compras,
            "notes": "Terms and Conditions of the Purchase Order",
        }

    @classmethod
    def _create_br_supplier(cls, name, vat, ie_code):
        """Create a Brazilian Supplier.

        The `vat` values are the ones used only by these tests: the
        localization refuses duplicated CNPJ, and the OCA CI installs the
        modules WITH the demo data (see `_check_cnpj_l10n_br_ie_code`).
        """
        return cls.env["res.partner"].create(
            {
                "name": name,
                "legal_name": name,
                "country_id": cls.env.ref("base.br").id,
                "state_id": cls.env.ref("base.state_br_sp").id,
                "city_id": cls.env.ref("l10n_br_base.city_3550308").id,
                "zip": "01311-000",
                "street_name": "Avenida Paulista",
                "street_number": "1",
                "district": "Bela Vista",
                "vat": vat,
                "l10n_br_ie_code": ie_code,
                "fiscal_profile_id": cls.env.ref(
                    "l10n_br_fiscal.partner_fiscal_profile_snc"
                ).id,
                "supplier_rank": 1,
                "property_supplier_payment_term_id": cls.pay_terms_a.id,
            }
        )

    def validate_picking(self, picking):
        """Confirm and validate the Picking with the full quantities."""
        picking.action_confirm()
        picking.action_assign()
        for move in picking.move_ids:
            move.quantity = move.product_uom_qty
        picking.button_validate()
        self.assertEqual(picking.state, "done")
        return picking
