# Copyright (C) 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

from psycopg2 import IntegrityError

from odoo import Command
from odoo.exceptions import ValidationError
from odoo.tests import Form, TransactionCase
from odoo.tools import mute_logger


class TestCostUnit(TransactionCase):
    """Net acquisition cost (cost_unit) derived from the line CST plus the
    buyer company tax regime (art. 301 RIR/2018, CPC 16).

    Reference invoice: price 800.00 + IPI 26.00 = fiscal total 826.00, with
    ICMS 96.00 highlighted. Expected unit cost by buyer regime:
    - Lucro Real (industry): 826 - ICMS - IPI - PIS - COFINS
    - Lucro Presumido (industry): 826 - ICMS - IPI (cumulative PIS/COFINS
      never credit)
    - Simples Nacional: 826.00 (takes no credit at all)
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company_presumido = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.company_real = cls.env.ref("l10n_br_base.empresa_lucro_real")
        cls.company_simples = cls.env.ref("l10n_br_base.empresa_simples_nacional")
        # Deterministic regime axes for the IPI gate:
        (cls.company_presumido + cls.company_real).write({"is_industry": True})
        cls.env.user.company_ids += (
            cls.company_presumido + cls.company_real + cls.company_simples
        )

        # A product of its own: a demo product would drag its stock in.
        cls.product = cls.env.ref("product.product_product_6").copy(
            {"name": "Net cost product (test)", "is_storable": True}
        )
        cls.fiscal_operation = cls.env.ref("l10n_br_fiscal.fo_compras")
        cls.fiscal_operation_line = cls.env.ref("l10n_br_fiscal.fo_compras_compras")
        cls.supplier = cls.env.ref("l10n_br_base.res_partner_intel")
        cls.supplier.tax_framework = "3"  # Normal
        # The net cost only applies under perpetual inventory.
        account, bridge = (
            cls.env["account.account"].create(
                {
                    "name": name,
                    "code": code,
                    "account_type": "asset_current",
                    "company_ids": [(6, 0, cls.company_presumido.ids)],
                }
            )
            for name, code in (
                ("Stock valuation (test)", "TSTCU"),
                ("Stock bridge (test)", "TSTCB"),
            )
        )
        journal = cls.env["account.journal"].create(
            {
                "name": "Stock journal (test)",
                "code": "TSTCJ",
                "type": "general",
                "company_id": cls.company_presumido.id,
            }
        )
        cls.product.categ_id.with_company(cls.company_presumido).write(
            {
                "property_stock_account_input_categ_id": bridge.id,
                "property_stock_account_output_categ_id": bridge.id,
                "property_stock_valuation_account_id": account.id,
                "property_stock_journal": journal.id,
                "property_valuation": "real_time",
                "property_cost_method": "fifo",
            }
        )

    def _core_price(self, move):
        """The unit price the move is valued at, for a move without lots."""
        return move._get_price_unit()[self.env["stock.lot"]]

    def _make_in_move(self, company, qty=1.0, price=800.0):
        move = (
            self.env["stock.move"]
            .with_company(company)
            .create(
                {
                    "name": self.product.name,
                    "product_id": self.product.id,
                    "product_uom": self.product.uom_id.id,
                    "product_uom_qty": qty,
                    "price_unit": price,
                    "location_id": self.env.ref("stock.stock_location_suppliers").id,
                    "location_dest_id": self.env.ref("stock.stock_location_stock").id,
                    "company_id": company.id,
                    "partner_id": self.supplier.id,
                    "fiscal_operation_id": self.fiscal_operation.id,
                    "fiscal_operation_line_id": self.fiscal_operation_line.id,
                }
            )
        )
        move = self._map_fiscal_taxes(move)
        # The fiscal amounts follow the quantity of the move, which in 18.0 is
        # the reserved one: reserve it, as a receipt ready to be validated.
        move._action_confirm()
        move._action_assign()
        return move

    @staticmethod
    def _map_fiscal_taxes(move):
        """The create of stock.move skips the mapping of the fiscal taxes and
        hands back the moves under that context: map them as the form does."""
        move = move.with_context(skip_compute_fiscal_tax_ids=False)
        move._compute_fiscal_tax_ids()
        return move

    def test_creditable_flags_lucro_real(self):
        """Lucro Real industry: every derivable domain with creditable CST."""
        move = self._make_in_move(self.company_real)
        self.assertTrue(move.icms_tax_is_creditable)
        self.assertTrue(move.ipi_tax_is_creditable)
        self.assertTrue(move.pis_tax_is_creditable)
        self.assertTrue(move.cofins_tax_is_creditable)
        # No general legal input credit - manual only:
        self.assertFalse(move.icmsst_tax_is_creditable)

    def test_creditable_flags_lucro_presumido(self):
        """Presumido: cumulative PIS/COFINS never credit, whatever the CST."""
        move = self._make_in_move(self.company_presumido)
        self.assertTrue(move.icms_tax_is_creditable)
        self.assertTrue(move.ipi_tax_is_creditable)
        self.assertFalse(move.pis_tax_is_creditable)
        self.assertFalse(move.cofins_tax_is_creditable)

    def test_creditable_flags_simples_buyer(self):
        """Simples Nacional buyer takes no credit (LC 123/2006, art. 23)."""
        move = self._make_in_move(self.company_simples)
        self.assertFalse(move.icms_tax_is_creditable)
        self.assertFalse(move.ipi_tax_is_creditable)
        self.assertFalse(move.pis_tax_is_creditable)
        self.assertFalse(move.cofins_tax_is_creditable)

    def test_cost_unit_by_regime(self):
        """cost_unit = fiscal total minus what each regime may credit."""
        move_real = self._make_in_move(self.company_real)
        expected_real = (
            move_real.fiscal_amount_total
            - move_real.icms_value
            - move_real.ipi_value
            - move_real.pis_value
            - move_real.cofins_value
        )
        self.assertGreater(move_real.icms_value, 0)
        self.assertAlmostEqual(move_real.cost_unit, expected_real, places=2)

        move_presumido = self._make_in_move(self.company_presumido)
        expected_presumido = (
            move_presumido.fiscal_amount_total
            - move_presumido.icms_value
            - move_presumido.ipi_value
        )
        self.assertAlmostEqual(move_presumido.cost_unit, expected_presumido, places=2)

        move_simples = self._make_in_move(self.company_simples)
        self.assertAlmostEqual(
            move_simples.cost_unit, move_simples.fiscal_amount_total, places=2
        )

    def _reason(self, code="TEST-DECISION"):
        return self.env["l10n_br_fiscal.creditability.reason"].create(
            {
                "code": code,
                "name": "Benefit conditioned on waiving the credit",
                "kind": "benefit",
                "legal_basis": "Decreto estadual de exemplo, art. 1",
            }
        )

    def test_manual_override_per_line(self):
        """The fiscal user has the last word: unchecking a derived flag
        keeps that tax in the cost (same product, other destination)."""
        move = self._make_in_move(self.company_presumido)
        net = move.cost_unit
        move.write(
            {
                "icms_tax_is_creditable": False,
                "creditability_reason_id": self._reason().id,
            }
        )
        self.assertEqual(move.creditability_origin, "manual")
        self.assertAlmostEqual(move.cost_unit, net + move.icms_value, places=2)

    def test_editing_a_box_asks_for_the_reason(self):
        """Unticking a box is a decision of the user, and a decision states
        why: without a reason the edit is refused, not silently undone."""
        move = self._make_in_move(self.company_presumido)
        with self.assertRaises(ValidationError), self.env.cr.savepoint():
            move.icms_tax_is_creditable = False
        self.assertEqual(move.creditability_origin, "derived")
        self.assertTrue(move.icms_tax_is_creditable)

    def test_editing_a_box_makes_the_decision_manual_and_keeps_it(self):
        """The edit survives what used to undo it: a change of the CFOP or of
        the regime of the company."""
        move = self._make_in_move(self.company_presumido)
        reason = self._reason()
        move.write(
            {"icms_tax_is_creditable": False, "creditability_reason_id": reason.id}
        )
        self.assertEqual(move.creditability_origin, "manual")
        self.assertEqual(move.creditability_reason_id, reason)
        cost = move.cost_unit

        move.cfop_id = self.env.ref("l10n_br_fiscal.cfop_1102")
        self.company_presumido.is_industry = False
        self.env.flush_all()

        self.assertFalse(move.icms_tax_is_creditable)
        self.assertEqual(move.creditability_origin, "manual")
        self.assertAlmostEqual(move.cost_unit, cost, places=2)

    def test_derived_flags_are_not_taken_for_a_decision(self):
        """The rules writing the flags again do not turn the origin manual."""
        move = self._make_in_move(self.company_presumido)
        move.cfop_id = self.env.ref("l10n_br_fiscal.cfop_1102")
        self.env.flush_all()
        self.assertEqual(move.creditability_origin, "derived")
        self.assertFalse(move.creditability_reason_id)

    def test_form_shows_the_origin_and_asks_the_reason(self):
        """On the form, unticking a box turns the origin manual at once and the
        reason becomes required."""
        move = self._make_in_move(self.company_presumido)
        # The tax page of the form is only shown for a move to be invoiced.
        move.invoice_state = "2binvoiced"
        with Form(move) as form:
            self.assertEqual(form.creditability_origin, "derived")
            form.icms_tax_is_creditable = False
            self.assertEqual(form.creditability_origin, "manual")
            form.creditability_reason_id = self._reason()
        self.assertEqual(move.creditability_origin, "manual")
        self.assertFalse(move.icms_tax_is_creditable)

    def test_get_price_unit_opt_in(self):
        """Valuation only switches to the net cost when the company opts in."""
        self.company_presumido.stock_valuation_via_stock_price = False
        move = self._make_in_move(self.company_presumido)
        self.assertFalse(move.valuation_via_stock_price)
        # Opted out means the core price is kept untouched. Asserting only
        # that it differs from cost_unit would hold by construction, since
        # the net cost always differs from the gross one when there is tax.
        self.assertAlmostEqual(self._core_price(move), move.price_unit, places=2)

        self.company_presumido.stock_valuation_via_stock_price = True
        move_opted = self._make_in_move(self.company_presumido)
        self.assertTrue(move_opted.valuation_via_stock_price)
        self.assertAlmostEqual(
            self._core_price(move_opted), move_opted.cost_unit, places=2
        )
        # And the net cost differs from the raw purchase price:
        self.assertNotEqual(move_opted.cost_unit, move_opted.price_unit)

    def test_ipi_not_creditable_for_non_industry(self):
        """A trader (non-industry) does not credit IPI: it stays in the cost."""
        self.company_presumido.write({"is_industry": False, "ripi": False})
        move = self._make_in_move(self.company_presumido)
        self.assertFalse(move.ipi_tax_is_creditable)
        # ICMS still credits (not gated by industry):
        self.assertTrue(move.icms_tax_is_creditable)
        expected = move.fiscal_amount_total - move.icms_value
        self.assertGreater(move.ipi_value, 0)
        self.assertAlmostEqual(move.cost_unit, expected, places=2)

    def test_freight_insurance_other_toggles(self):
        """Freight/insurance/other are in the fiscal total; the toggles decide
        whether they stay in the inventory cost."""
        move = self._make_in_move(self.company_simples)  # no tax credit noise
        move.write(
            {
                "freight_value": 30.0,
                "insurance_value": 20.0,
                "other_value": 10.0,
            }
        )
        with_costs = move.cost_unit
        # Turning a toggle off removes that component from the cost:
        move.freight_value_to_stock = False
        self.assertAlmostEqual(
            move.cost_unit, with_costs - 30.0 / move.product_uom_qty, places=2
        )
        move.insurance_value_to_stock = False
        move.other_value_to_stock = False
        self.assertAlmostEqual(
            move.cost_unit, with_costs - 60.0 / move.product_uom_qty, places=2
        )

    def test_csosn_credit_reduces_cost_non_simples_buyer(self):
        """The CSOSN 101/201 credit passed on by a Simples supplier reduces
        the cost for a non-Simples buyer (LC 123/2006, art. 23)."""
        move = self._make_in_move(self.company_presumido)
        base = move.cost_unit
        move.icmssn_credit_value = 50.0
        self.assertAlmostEqual(
            move.cost_unit, base - 50.0 / move.product_uom_qty, places=2
        )

    def test_csosn_credit_ignored_for_simples_buyer(self):
        """A Simples buyer takes no credit, so the CSOSN value does not
        reduce its cost."""
        move = self._make_in_move(self.company_simples)
        base = move.cost_unit
        move.icmssn_credit_value = 50.0
        self.assertAlmostEqual(move.cost_unit, base, places=2)

    def test_icms_relief_not_double_counted(self):
        """ICMS relief deducted from the document (indDeduzDeson 1) is already
        removed from fiscal_amount_total, so cost_unit must not subtract it a
        second time."""
        move = self._make_in_move(self.company_presumido)
        total_before = move.fiscal_amount_total
        cost_before = move.cost_unit

        move.write({"icms_relief_type": "1", "icms_relief_value": 40.0})

        self.assertAlmostEqual(move.fiscal_amount_total, total_before - 40.0, places=2)
        self.assertAlmostEqual(
            move.cost_unit,
            cost_before - 40.0 / move.product_uom_qty,
            places=2,
        )

    def test_own_use_destination_blocks_every_credit(self):
        """Own use and consumption recovers nothing on the acquisition."""
        move = self._make_in_move(self.company_real)
        self.assertTrue(move.icms_tax_is_creditable)

        move.cfop_id = self.env.ref("l10n_br_fiscal.cfop_1556")

        self.assertFalse(move.icms_tax_is_creditable)
        self.assertFalse(move.ipi_tax_is_creditable)
        self.assertFalse(move.pis_tax_is_creditable)
        self.assertFalse(move.cofins_tax_is_creditable)
        self.assertAlmostEqual(
            move.cost_unit,
            move.fiscal_amount_total / move.product_uom_qty,
            places=2,
        )

    def test_fixed_asset_destination_blocks_every_credit(self):
        """A fixed asset keeps the tax in the cost of the asset."""
        move = self._make_in_move(self.company_real)
        move.cfop_id = self.env.ref("l10n_br_fiscal.cfop_1551")

        self.assertFalse(move.icms_tax_is_creditable)
        self.assertFalse(move.ipi_tax_is_creditable)
        self.assertFalse(move.pis_tax_is_creditable)
        self.assertFalse(move.cofins_tax_is_creditable)

    def test_transfer_destination_keeps_the_credit(self):
        """The destination gate is a veto, never a permission."""
        move = self._make_in_move(self.company_real)
        move.cfop_id = self.env.ref("l10n_br_fiscal.cfop_1151")
        self.assertTrue(move.icms_tax_is_creditable)

    def test_simples_supplier_grants_no_icms_credit(self):
        """A Simples supplier highlights no ICMS, so none can be credited."""
        self.supplier.tax_framework = "1"  # Simples Nacional
        move = self._make_in_move(self.company_real)

        self.assertFalse(move.icms_tax_is_creditable)
        # PIS and COFINS are taken at the buyer own rates and do not depend
        # on the supplier regime (ADI SRF 15/2007).
        self.assertTrue(move.pis_tax_is_creditable)
        self.assertTrue(move.cofins_tax_is_creditable)

    def test_simples_supplier_with_transferred_credit(self):
        """CSOSN 101/201 states a credit, and only then it is taken."""
        self.supplier.tax_framework = "1"
        move = self._make_in_move(self.company_real)
        move.icmssn_credit_value = 50.0
        self.assertTrue(move.icms_tax_is_creditable)

    def test_withholding_does_not_reduce_the_cost(self):
        """A withholding is a financial obligation, not a smaller cost."""
        move = self._make_in_move(self.company_simples)  # no credit noise
        cost_before = move.cost_unit

        move.amount_tax_withholding = 70.0

        self.assertAlmostEqual(move.cost_unit, cost_before, places=2)

    def test_cst_data_defaults(self):
        """Key audited defaults on the CST data (creditability by nature)."""
        ref = self.env.ref
        self.assertTrue(ref("l10n_br_fiscal.cst_icms_00").default_creditable_tax)
        self.assertTrue(ref("l10n_br_fiscal.cst_icms_10").default_creditable_tax)
        self.assertFalse(ref("l10n_br_fiscal.cst_icms_51").default_creditable_tax)
        self.assertFalse(ref("l10n_br_fiscal.cst_icms_60").default_creditable_tax)
        self.assertTrue(ref("l10n_br_fiscal.cst_icmssn_101").default_creditable_tax)
        self.assertFalse(ref("l10n_br_fiscal.cst_icmssn_102").default_creditable_tax)
        self.assertTrue(ref("l10n_br_fiscal.cst_ipi_00").default_creditable_tax)
        self.assertFalse(ref("l10n_br_fiscal.cst_ipi_02").default_creditable_tax)
        self.assertTrue(ref("l10n_br_fiscal.cst_pis_50").default_creditable_tax)
        self.assertFalse(ref("l10n_br_fiscal.cst_pis_70").default_creditable_tax)
        self.assertFalse(ref("l10n_br_fiscal.cst_cofins_75").default_creditable_tax)

    # ------------------------------------------------------------------
    # Who decided the creditability
    # ------------------------------------------------------------------

    def test_manual_decision_survives_recompute(self):
        """A decision taken by the user is not overwritten by the rules."""
        reason = self.env["l10n_br_fiscal.creditability.reason"].create(
            {
                "code": "TEST-BENEFIT",
                "name": "Benefit conditioned on waiving the credit",
                "kind": "benefit",
                "legal_basis": "Decreto estadual de exemplo, art. 1",
            }
        )
        move = self._make_in_move(self.company_presumido)
        self.assertTrue(move.icms_tax_is_creditable)

        move.write(
            {
                "creditability_origin": "manual",
                "creditability_reason_id": reason.id,
                "icms_tax_is_creditable": False,
            }
        )
        cost_with_icms = move.cost_unit

        move.cfop_id = self.env.ref("l10n_br_fiscal.cfop_1102")

        self.assertFalse(move.icms_tax_is_creditable)
        self.assertAlmostEqual(move.cost_unit, cost_with_icms, places=2)

    def test_manual_decision_requires_a_reason(self):
        """A manual decision without a reason is refused."""
        move = self._make_in_move(self.company_presumido)
        with self.assertRaises(ValidationError):
            move.creditability_origin = "manual"

    def test_reason_only_on_a_manual_decision(self):
        """A reason on a derived line is refused."""
        reason = self.env["l10n_br_fiscal.creditability.reason"].create(
            {
                "code": "TEST-COURT",
                "name": "Court decision",
                "kind": "court_decision",
                "legal_basis": "Processo de exemplo 0000000-00",
            }
        )
        move = self._make_in_move(self.company_presumido)
        with self.assertRaises(ValidationError):
            move.creditability_reason_id = reason.id

    def test_undetermined_is_valued_gross(self):
        """An undetermined line takes no credit."""
        move = self._make_in_move(self.company_presumido)
        self.assertLess(move.cost_unit, move.fiscal_amount_total)

        move.creditability_origin = "undetermined"

        self.assertAlmostEqual(
            move.cost_unit,
            move.fiscal_amount_total / move.product_uom_qty,
            places=2,
        )

    def test_reason_legal_basis_is_required(self):
        """A reason without a legal basis is refused."""
        with self.assertRaises(IntegrityError), mute_logger("odoo.sql_db"):
            self.env["l10n_br_fiscal.creditability.reason"].create(
                {"code": "TEST-NOBASIS", "name": "No basis", "kind": "other"}
            )

    def test_cost_tax_map_matches_the_valuation(self):
        """The map agrees with what the valuation subtracts."""
        move = self._make_in_move(self.company_presumido)
        tax_map = move._get_stock_cost_tax_map()

        self.assertEqual(tax_map["icms"], "credit")
        self.assertEqual(tax_map["ipi"], "credit")
        # Cumulative regime: PIS and COFINS stay in the cost.
        self.assertEqual(tax_map["pis"], "cost")
        self.assertEqual(tax_map["cofins"], "cost")

    def test_cost_tax_map_of_an_undetermined_line(self):
        """An undetermined line reports every tax as cost, as it is valued."""
        move = self._make_in_move(self.company_presumido)
        move.creditability_origin = "undetermined"

        self.assertEqual(
            set(move._get_stock_cost_tax_map().values()),
            {"cost"},
        )

    # ------------------------------------------------------------------
    # The bill books what the layer was valued with
    # ------------------------------------------------------------------

    def _bill_line(self, company):
        """The fiscal line of a purchase document of the company."""
        document = self.env["l10n_br_fiscal.document"].create(
            {
                "company_id": company.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "document_serie": "1",
                "document_number": "7001",
                "issuer": "partner",
                "partner_id": self.supplier.id,
                "fiscal_operation_id": self.fiscal_operation.id,
                "fiscal_operation_type": "in",
                "fiscal_line_ids": [
                    Command.create(
                        {
                            "name": self.product.name,
                            "product_id": self.product.id,
                            "uom_id": self.product.uom_id.id,
                            "quantity": 1.0,
                            "price_unit": 800.0,
                            "fiscal_operation_id": self.fiscal_operation.id,
                            "fiscal_operation_line_id": self.fiscal_operation_line.id,
                        }
                    )
                ],
            }
        )
        return document.fiscal_line_ids

    def _decide_by_hand(self, move, **boxes):
        move.write(dict(boxes, creditability_reason_id=self._reason().id))

    def _moves_of(self, line, moves):
        return patch.object(
            type(line), "_get_creditability_stock_moves", return_value=moves
        )

    def test_bill_line_without_a_move_keeps_the_derived_map(self):
        line = self._bill_line(self.company_presumido)
        self.assertEqual(line.cfop_id.type_in_out, "in")
        self.assertEqual(
            line._get_tax_creditability_map(),
            {"icms": "credit", "ipi": "credit", "pis": "cost", "cofins": "cost"},
        )

    def test_bill_line_reads_the_decision_recorded_on_the_move(self):
        """The layer is valued from the decision of the move, a manual one
        included: the line of the bill has to read it, not derive another."""
        line = self._bill_line(self.company_presumido)
        move = self._make_in_move(self.company_presumido)
        self._decide_by_hand(move, icms_tax_is_creditable=False)
        self.assertEqual(
            line._get_tax_creditability_map()["icms"],
            "credit",
            "derived from the rules while there is no move",
        )
        with self._moves_of(line, move):
            tax_map = line._get_tax_creditability_map()
        self.assertEqual(tax_map["icms"], "cost")
        self.assertEqual(tax_map, move._get_stock_cost_tax_map())

    def test_bill_line_of_an_undetermined_move_books_everything_as_cost(self):
        line = self._bill_line(self.company_presumido)
        move = self._make_in_move(self.company_presumido)
        move.creditability_origin = "undetermined"
        with self._moves_of(line, move):
            self.assertEqual(set(line._get_tax_creditability_map().values()), {"cost"})

    def test_bill_line_credits_a_tax_only_when_every_move_credits_it(self):
        line = self._bill_line(self.company_presumido)
        move_credit = self._make_in_move(self.company_presumido)
        move_cost = self._make_in_move(self.company_presumido)
        self._decide_by_hand(move_cost, icms_tax_is_creditable=False)
        with self._moves_of(line, move_credit | move_cost):
            tax_map = line._get_tax_creditability_map()
        self.assertEqual(tax_map["icms"], "cost")
        self.assertEqual(tax_map["ipi"], "credit")
