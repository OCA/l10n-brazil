# Copyright (C) 2026  Akretion
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest import mock

from odoo.tests import TransactionCase, tagged
from odoo.tools.convert import convert_file

from ..hooks import (
    create_locations_quants,
    ensure_demo_warehouse,
    post_init_hook,
    pre_init_hook,
    set_stock_warehouse_external_ids,
)


@tagged("post_install", "-at_install")
class TestDemoDataHooks(TransactionCase):
    """Test that the hooks in l10n_br_stock correctly set up demo data.

    These hooks run during module installation (pre_init_hook and
    post_init_hook). They create demo warehouses, set external IDs on
    warehouse sub-records (locations, picking types), and create stock
    quants so that other modules (sale_stock, purchase_stock, ...) have
    inventory to work with.
    """

    # ---- warehouse external ID suffixes set by set_stock_warehouse_external_ids
    WH_XID_SUFFIXES = [
        "",
        "_loc_stock_id",
        "_view_location",
        "_input_location",
        "_quality_control_location",
        "_pack_location",
        "_output_location",
        "_picking_type_in",
        "_picking_type_internal",
        "_pick_type_internal",
        "_pack_type_internal",
        "_picking_type_out",
    ]

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls._setup_demo_data()

    @classmethod
    def _setup_demo_data(cls):
        """Build the minimal demo fixtures and run the install hooks, so the
        hooks are also exercised on databases installed without demo data."""
        product = cls.env["product.product"].create(
            {
                "name": "Hook Test Product",
                "type": "consu",
                "is_storable": True,
            }
        )
        for name in (
            "product_product_24",
            "product_product_7",
            "product_product_6",
            "product_product_9",
            "product_product_10",
            "product_product_11",
            "product_product_11b",
            "product_product_4",
            "product_product_4b",
            "product_product_4c",
            "product_product_12",
            "product_product_13",
            "product_product_27",
            "product_product_3",
            "product_product_25",
        ):
            if not cls.env.ref(f"product.{name}", raise_if_not_found=False):
                cls.env["ir.model.data"].create(
                    {
                        "module": "product",
                        "name": name,
                        "model": "product.product",
                        "res_id": product.id,
                        "noupdate": True,
                    }
                )
        for suffix, name in (
            ("empresa_simples_nacional", "Hook ESN"),
            ("empresa_lucro_presumido", "Hook ELP"),
            ("empresa_lucro_real", "Hook ELR"),
        ):
            if not cls.env.ref(f"l10n_br_base.{suffix}", raise_if_not_found=False):
                company = cls.env["res.company"].create(
                    {"name": name, "country_id": cls.env.ref("base.br").id}
                )
                cls.env["ir.model.data"].create(
                    {
                        "module": "l10n_br_base",
                        "name": suffix,
                        "model": "res.company",
                        "res_id": company.id,
                        "noupdate": True,
                    }
                )
        cls.env.cr.execute(
            "UPDATE ir_module_module SET demo = true "
            "WHERE name IN ('stock', 'l10n_br_stock')"
        )
        cls.env.invalidate_all()
        pre_init_hook(cls.env)
        post_init_hook(cls.env)
        convert_file(
            cls.env,
            module="l10n_br_stock",
            filename="demo/stock_location_demo.xml",
            idref={},
            mode="init",
            noupdate=True,
        )

    def _resolve_warehouse(self, company_xid):
        """Resolve a warehouse via its external ID and assert it exists."""
        wh = self.env.ref(company_xid, raise_if_not_found=False)
        self.assertTrue(wh, f"Warehouse {company_xid} should exist")
        return wh

    def test_warehouse_external_ids(self):
        """Warehouses for demo companies have proper external IDs."""
        for company_xid in (
            "l10n_br_stock.wh_empresa_simples_nacional",
            "l10n_br_stock.wh_empresa_lucro_presumido",
        ):
            wh = self._resolve_warehouse(company_xid)
            self.assertTrue(wh.active, f"Warehouse {company_xid} should be active")
            self.assertTrue(
                wh.lot_stock_id, f"{company_xid} should have a stock location"
            )

    def test_warehouse_sub_records_external_ids(self):
        """All warehouse sub-records (locations, picking types) have xids."""
        for prefix in (
            "l10n_br_stock.wh_empresa_simples_nacional",
            "l10n_br_stock.wh_empresa_lucro_presumido",
        ):
            for suffix in self.WH_XID_SUFFIXES:
                xid = f"{prefix}{suffix}"
                record = self.env.ref(xid, raise_if_not_found=False)
                self.assertTrue(
                    record,
                    f"External ID {xid} should resolve to a record",
                )

    def test_warehouse_company_link(self):
        """Each warehouse is linked to the correct demo company."""
        company_sn = self.env.ref("l10n_br_base.empresa_simples_nacional")
        company_lp = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        wh_sn = self._resolve_warehouse("l10n_br_stock.wh_empresa_simples_nacional")
        wh_lp = self._resolve_warehouse("l10n_br_stock.wh_empresa_lucro_presumido")
        self.assertEqual(wh_sn.company_id, company_sn)
        self.assertEqual(wh_lp.company_id, company_lp)

    def test_stock_quants_created(self):
        """post_init_hook created quants with inventory for demo products."""
        wh_sn = self._resolve_warehouse("l10n_br_stock.wh_empresa_simples_nacional")
        quants = self.env["stock.quant"].search(
            [("location_id", "=", wh_sn.lot_stock_id.id)]
        )
        self.assertTrue(
            quants,
            "Should have stock quants in Simples Nacional warehouse",
        )
        # The hook creates 500 units per product; at least some should remain
        product_24 = self.env.ref("product.product_product_24")
        quant_24 = quants.filtered(lambda q: q.product_id == product_24)
        self.assertTrue(
            quant_24,
            "product_product_24 should have a quant in the ESN warehouse",
        )

    def test_demo_shelf_locations(self):
        """Demo shelf locations are correctly linked to warehouse stock."""
        loc_sn = self.env.ref("l10n_br_stock.wh_empresa_simples_nacional_loc_stock_id")
        loc_lp = self.env.ref("l10n_br_stock.wh_empresa_lucro_presumido_loc_stock_id")
        shelf_sn_1 = self.env.ref("l10n_br_stock.stock_location_sn_shelf_1")
        shelf_lp_1 = self.env.ref("l10n_br_stock.stock_location_lp_shelf_1")
        self.assertEqual(shelf_sn_1.location_id, loc_sn)
        self.assertEqual(shelf_lp_1.location_id, loc_lp)

    def test_picking_search_by_partner_fields(self):
        """Stock picking search view supports legal_name and IE search."""
        # The model has the related fields
        picking = self.env["stock.picking"].new()
        self.assertIn(
            "legal_name",
            picking._fields,
            "stock.picking should have legal_name field",
        )
        self.assertIn(
            "l10n_br_ie_code",
            picking._fields,
            "stock.picking should have l10n_br_ie_code field",
        )

        # The fields are searchable (have a search method or are stored)
        for field_name in ("legal_name", "l10n_br_ie_code"):
            pickings = self.env["stock.picking"].search(
                [(field_name, "ilike", "Cliente")]
            )
            # search should not raise even if no results
            self.assertIsInstance(pickings, type(self.env["stock.picking"]))

    def test_hook_helpers_without_demo_data(self):
        """The hook helpers work on any company, even without demo data."""
        # Stock auto-creates a warehouse during tests; disable that branch
        # for this company so ensure_demo_warehouse actually creates it.
        with mock.patch("odoo.modules.module.current_test", False):
            company = self.env["res.company"].create(
                {"name": "Hook Test Company", "country_id": self.env.ref("base.br").id}
            )
        external_id = "test_stock_hook_company"
        self.env["ir.model.data"].create(
            {
                "module": "l10n_br_base",
                "name": external_id,
                "model": "res.company",
                "res_id": company.id,
                "noupdate": True,
            }
        )
        company_xid = f"l10n_br_base.{external_id}"

        # Missing company and missing warehouse are no-ops.
        self.assertIsNone(
            ensure_demo_warehouse(self.env, "l10n_br_base.missing_company", "MIS")
        )
        self.assertIsNone(
            set_stock_warehouse_external_ids(self.env, "l10n_br_base.missing_company")
        )
        self.assertIsNone(set_stock_warehouse_external_ids(self.env, company_xid))

        # The warehouse is created once and the call is idempotent.
        warehouse = ensure_demo_warehouse(self.env, company_xid, "HTC")
        self.assertEqual(warehouse.company_id, company)
        self.assertEqual(ensure_demo_warehouse(self.env, company_xid, "HTC"), warehouse)

        # All warehouse sub-records get external IDs.
        set_stock_warehouse_external_ids(self.env, company_xid)
        prefix = f"l10n_br_stock.wh_{external_id}"
        self.assertEqual(self.env.ref(prefix), warehouse)
        for suffix in self.WH_XID_SUFFIXES:
            self.assertTrue(self.env.ref(f"{prefix}{suffix}"))

        # The quants helper creates inventory for the given products.
        product = self.env["product.product"].create(
            {
                "name": "Hook Test Product",
                "type": "consu",
                "is_storable": True,
            }
        )
        create_locations_quants(self.env, warehouse.lot_stock_id, [product])
        quant = self.env["stock.quant"].search(
            [
                ("product_id", "=", product.id),
                ("location_id", "=", warehouse.lot_stock_id.id),
            ]
        )
        self.assertTrue(quant)
        self.assertAlmostEqual(quant.quantity, 500.0)

    def test_hooks_are_callable(self):
        """The install hooks created the demo warehouses for all companies."""
        for company_xid, warehouse_xid in (
            (
                "l10n_br_base.empresa_simples_nacional",
                "l10n_br_stock.wh_empresa_simples_nacional",
            ),
            (
                "l10n_br_base.empresa_lucro_presumido",
                "l10n_br_stock.wh_empresa_lucro_presumido",
            ),
            (
                "l10n_br_base.empresa_lucro_real",
                "l10n_br_stock.wh_empresa_lucro_real",
            ),
        ):
            warehouse = self.env.ref(warehouse_xid)
            self.assertEqual(warehouse.company_id, self.env.ref(company_xid))
