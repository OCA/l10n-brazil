# Copyright (C) 2021  Ygor Carvalho - KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import fields
from odoo.tests.common import tagged

from .common import AccountMoveBRCommon


@tagged("post_install", "-at_install")
class TestInvoiceRefund(AccountMoveBRCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.configure_normal_company_taxes()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))

        cls.sale_account = cls.env["account.account"].create(
            dict(
                code="X1020",
                name="Product Refund Sales - (test)",
                account_type="income",
            )
        )

        cls.refund_journal = cls.env["account.journal"].create(
            dict(
                name="Refund Journal - (test)",
                code="TREJ",
                type="sale",
                refund_sequence=True,
                default_account_id=cls.sale_account.id,
            )
        )

        cls.reverse_vals = {
            "date": fields.Date.from_string("2019-02-01"),
            "reason": "no reason",
            # "refund_method": "refund",
            "journal_id": cls.refund_journal.id,
        }

        cls.invoice = cls._create_test_invoice("Test Refund Invoice", "Refund Test")

    @classmethod
    def _create_test_invoice(cls, name, line_name):
        """Helper method to create a test invoice with standard configuration"""
        return cls.env["account.move"].create(
            dict(
                name=name,
                move_type="out_invoice",
                invoice_payment_term_id=cls.env.ref(
                    "account.account_payment_term_advance"
                ).id,
                partner_id=cls.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                journal_id=cls.refund_journal.id,
                document_type_id=cls.env.ref("l10n_br_fiscal.document_55").id,
                document_serie_id=cls.empresa_lc_document_55_serie_1.id,
                invoice_line_ids=[
                    (
                        0,
                        0,
                        {
                            "product_id": cls.env.ref("product.product_product_6").id,
                            "quantity": 1.0,
                            "price_unit": 100.0,
                            "account_id": cls.env["account.account"]
                            .search(
                                [
                                    (
                                        "account_type",
                                        "=",
                                        "income",
                                    ),
                                    ("company_ids", "in", cls.env.company.id),
                                ],
                                limit=1,
                            )
                            .id,
                            "name": line_name,
                            "uom_id": cls.env.ref("uom.product_uom_unit").id,
                        },
                    )
                ],
            )
        )

    def _create_fiscal_operation(self, name, code, has_journal=False):
        """Helper method to create a fiscal operation for testing"""
        vals = {
            "name": name,
            "code": code,
            "fiscal_operation_type": "out",
            "fiscal_type": "sale",
        }
        if has_journal:
            vals["journal_id"] = self.refund_journal.id
        return self.env["l10n_br_fiscal.operation"].create(vals)

    def _create_move_reversal(
        self, invoice, force_fiscal_operation_id=None, journal_id=None
    ):
        """Helper method to create AccountMoveReversal with proper context"""
        invoice.action_post()
        vals = {}
        if journal_id:
            vals["journal_id"] = journal_id
        if force_fiscal_operation_id:
            vals["force_fiscal_operation_id"] = force_fiscal_operation_id.id

        return (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=invoice.ids)
            .create(vals)
        )

    def test_refund(self):
        """Test refund creation with proper fiscal operations.

        In Odoo 17, we cannot modify posted invoice lines, so we create
        the invoice with fiscal operations already set.
        """
        reverse_vals = self.reverse_vals

        # Create invoice with fiscal operations already set (Odoo 17 constraint)
        invoice = self.env["account.move"].create(
            dict(
                name="Test Refund Invoice With Op",
                move_type="out_invoice",
                invoice_payment_term_id=self.env.ref(
                    "account.account_payment_term_advance"
                ).id,
                partner_id=self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                journal_id=self.refund_journal.id,
                document_type_id=self.env.ref("l10n_br_fiscal.document_55").id,
                document_serie_id=self.empresa_lc_document_55_serie_1.id,
                fiscal_operation_id=self.env.ref("l10n_br_fiscal.fo_venda").id,
                invoice_line_ids=[
                    (
                        0,
                        0,
                        {
                            "product_id": self.env.ref("product.product_product_6").id,
                            "quantity": 1.0,
                            "price_unit": 100.0,
                            "account_id": self.env["account.account"]
                            .search(
                                [
                                    ("account_type", "=", "income"),
                                    ("company_ids", "in", self.env.company.id),
                                ],
                                limit=1,
                            )
                            .id,
                            "name": "Refund Test With Op",
                            "uom_id": self.env.ref("uom.product_uom_unit").id,
                            "fiscal_operation_id": self.env.ref(
                                "l10n_br_fiscal.fo_venda"
                            ).id,
                            "fiscal_operation_line_id": self.env.ref(
                                "l10n_br_fiscal.fo_venda_venda"
                            ).id,
                        },
                    )
                ],
            )
        )

        self.assertEqual(
            invoice.state,
            "draft",
            "Invoice should be in state Draft",
        )

        invoice.action_post()
        self.assertEqual(
            invoice.state,
            "posted",
            "Invoice should be in state Posted",
        )

        move_reversal = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=invoice.ids)
            .create(reverse_vals)
        )

        reversal = move_reversal.reverse_moves()
        reverse_move = self.env["account.move"].browse(reversal["res_id"])

        self.assertTrue(reverse_move)

        self.assertEqual(
            reverse_move.operation_name,
            "Devolução de Venda",
            "The refund process was unsuccessful.",
        )

    def test_refund_force_fiscal_operation(self):
        reverse_vals = self.reverse_vals
        invoice = self.invoice

        invoice.with_context(
            check_move_validity=False
        ).fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        invoice.with_context(
            check_move_validity=False, force_delete=True
        ).invoice_line_ids.write(
            {
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_venda").id,
                "fiscal_operation_line_id": self.env.ref(
                    "l10n_br_fiscal.fo_venda_venda"
                ).id,
            }
        )

        invoice.action_post()
        self.assertEqual(
            invoice.state,
            "posted",
            "Invoice should be in state Posted",
        )

        reverse_vals.update(
            {
                "force_fiscal_operation_id": self.env.ref(
                    "l10n_br_fiscal.fo_simples_remessa"
                ).id
            }
        )
        move_reversal = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=invoice.ids)
            .create(reverse_vals)
        )

        reversal = move_reversal.reverse_moves()
        reverse_move = self.env["account.move"].browse(reversal["res_id"])

        self.assertTrue(reverse_move)

        self.assertEqual(
            reverse_move.operation_name,
            "Simples Remessa",
            "The force fiscal operation process was unsuccessful.",
        )

    def test_compute_journal_id_with_force_fiscal_operation_journal(self):
        """Test _compute_journal_id when force_fiscal_operation has journal_id"""
        fiscal_operation = self._create_fiscal_operation(
            "Test Operation with Journal", "TEST_OP", has_journal=True
        )

        # Create a different journal to test the override
        different_journal = self.env["account.journal"].create(
            {
                "name": "Different Journal - (test)",
                "code": "DIFF",
                "type": "sale",
                "default_account_id": self.sale_account.id,
            }
        )

        invoice = self._create_test_invoice("Test Refund Invoice 2", "Refund Test 2")
        move_reversal = self._create_move_reversal(
            invoice,
            force_fiscal_operation_id=fiscal_operation,
            journal_id=different_journal.id,
        )

        # Store original journal_id
        original_journal_id = move_reversal.journal_id.id

        move_reversal._compute_journal_id()

        # Should be overridden by force_fiscal_operation_id.journal_id
        self.assertEqual(
            move_reversal.journal_id.id,
            self.refund_journal.id,
            "Journal ID should be set from force_fiscal_operation_id.journal_id",
        )
        self.assertNotEqual(
            move_reversal.journal_id.id,
            original_journal_id,
            "Journal ID should be overridden by force_fiscal_operation_id.journal_id",
        )

    def test_compute_journal_id_without_force_fiscal_operation_journal(self):
        """Test _compute_journal_id when force_fiscal_operation has no journal_id"""
        fiscal_operation = self._create_fiscal_operation(
            "Test Operation without Journal", "TEST_OP_NO_JOURNAL", has_journal=False
        )

        invoice = self._create_test_invoice("Test Refund Invoice 3", "Refund Test 3")
        move_reversal = self._create_move_reversal(
            invoice,
            force_fiscal_operation_id=fiscal_operation,
            journal_id=self.refund_journal.id,
        )

        # Store original journal_id
        original_journal_id = move_reversal.journal_id.id

        move_reversal._compute_journal_id()

        # Should remain unchanged since force_fiscal_operation has no journal_id
        self.assertEqual(
            move_reversal.journal_id.id,
            original_journal_id,
            "Journal ID should remain unchanged when force_fiscal_operation\
                has no journal_id",
        )

    def test_compute_journal_id_without_force_fiscal_operation_id(self):
        """Test _compute_journal_id when force_fiscal_operation_id is not set"""
        invoice = self._create_test_invoice("Test Refund Invoice 4", "Refund Test 4")
        move_reversal = self._create_move_reversal(
            invoice, journal_id=self.refund_journal.id
        )

        # Store original journal_id
        original_journal_id = move_reversal.journal_id.id

        move_reversal._compute_journal_id()

        # Should remain unchanged since there's no force_fiscal_operation_id
        self.assertEqual(
            move_reversal.journal_id.id,
            original_journal_id,
            "Journal ID should remain unchanged when force_fiscal_operation_id\
                 is not set",
        )

    def test_reversal_create_without_journal_id_uses_force_operation_journal(self):
        fiscal_operation = self.env.ref("l10n_br_fiscal.fo_devolucao_venda")
        fiscal_operation.with_company(self.env.company).journal_id = self.refund_journal

        invoice = self._create_test_invoice(
            "Test Refund Invoice without journal_id",
            "Refund Test without journal_id",
        )
        move_reversal = self._create_move_reversal(
            invoice,
            force_fiscal_operation_id=fiscal_operation,
            journal_id=None,
        )

        self.assertEqual(move_reversal.journal_id.id, self.refund_journal.id)

    def test_refund_as_credit_note(self):
        """A refund on a credit note operation is a credit note, whose type
        is set on the refund (NT 2025.002)."""
        credit_note = self.env["l10n_br_fiscal.operation"].create(
            {
                "name": "Nota de Crédito",
                "code": "NC",
                "fiscal_operation_type": "in",
                "fiscal_type": "sale_refund",
                "edoc_purpose": "5",
            }
        )
        invoice = self._create_test_invoice("Test Credit Note", "Credit Note Test")
        # the reversal needs the fiscal operation of the source invoice
        invoice.with_context(
            check_move_validity=False
        ).fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        invoice.with_context(
            check_move_validity=False, force_delete=True
        ).invoice_line_ids.write(
            {
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_venda").id,
                "fiscal_operation_line_id": self.env.ref(
                    "l10n_br_fiscal.fo_venda_venda"
                ).id,
            }
        )
        move_reversal = self._create_move_reversal(
            invoice,
            force_fiscal_operation_id=credit_note,
            journal_id=self.refund_journal.id,
        )
        reversal = move_reversal.reverse_moves()
        refund = self.env["account.move"].browse(reversal["res_id"])

        self.assertEqual(refund.edoc_purpose, "5")
        self.assertFalse(refund.edoc_refund_credit_type)
        refund.edoc_refund_credit_type = "04"
        self.assertEqual(refund.fiscal_document_id.edoc_refund_credit_type, "04")

    def _create_invoice_with_replaced_tax(self, document_date=False):
        operation = self.env.ref("l10n_br_fiscal.fo_venda")
        (operation | operation.return_fiscal_operation_id).line_ids.write(
            {
                "tax_classification_id": self.env.ref(
                    "l10n_br_fiscal.tax_classification_000001"
                ).id
            }
        )
        return self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "journal_id": self.refund_journal.id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "document_serie_id": self.empresa_lc_document_55_serie_1.id,
                "document_date": document_date,
                "fiscal_operation_id": operation.id,
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product_a.id,
                            "price_unit": 100.0,
                            "fiscal_operation_id": operation.id,
                            "fiscal_operation_line_id": self.env.ref(
                                "l10n_br_fiscal.fo_venda_revenda"
                            ).id,
                        },
                    )
                ],
            }
        )

    def test_refund_keeps_tax_of_the_invoice_date(self):
        """The return of an invoice older than the replacement of a tax."""
        old_tax = self.env.ref("l10n_br_fiscal.tax_cbs_0_9")
        old_tax.replaced_on = "2020-01-01"
        invoice = self._create_invoice_with_replaced_tax("2019-12-15")
        self.assertEqual(invoice.invoice_line_ids.cbs_tax_id, old_tax)
        invoice.action_post()
        reversal = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=invoice.ids)
            .create({"journal_id": self.refund_journal.id})
            .reverse_moves()
        )
        refund = self.env["account.move"].browse(reversal["res_id"])
        self.assertEqual(refund.invoice_line_ids.cbs_tax_id, old_tax)

    def test_draft_confirmed_after_the_replacement(self):
        """The date of the document is only set on the confirmation."""
        old_tax = self.env.ref("l10n_br_fiscal.tax_cbs_0_9")
        old_tax.replaced_on = "2099-01-01"
        invoice = self._create_invoice_with_replaced_tax()
        line = invoice.invoice_line_ids
        self.assertEqual(line.cbs_tax_id, old_tax)
        total = invoice.amount_total
        old_tax.replaced_on = "2020-01-01"
        invoice.action_post()
        self.assertEqual(line.cbs_tax_id, old_tax.replaced_by_id)
        self.assertAlmostEqual(line.cbs_value, line.cbs_base * 0.104, 2)
        cbs_items = invoice.line_ids.filtered(lambda item: "CBS" in (item.name or ""))
        self.assertAlmostEqual(abs(sum(cbs_items.mapped("balance"))), line.cbs_value, 2)
        self.assertEqual(invoice.amount_total, total)

    def test_draft_refresh_keeps_typed_values(self):
        """Only the replaced tax changes on the confirmation."""
        old_tax = self.env.ref("l10n_br_fiscal.tax_cbs_0_9")
        old_tax.replaced_on = "2099-01-01"
        invoice = self._create_invoice_with_replaced_tax()
        line = invoice.invoice_line_ids
        line.write({"icms_base": 90.0, "icms_value": 10.8})
        line.write({"ipi_base": 100.0, "ipi_value": 3.0, "pis_value": 1.0})

        def get_values():
            values = {
                name: line[name]
                for name in line.fiscal_document_line_id._build_null_mask_dict()
                if not name.startswith(("cbs_", "amount_tax_included"))
            }
            values["items"] = sorted(
                (item.account_id.code, item.balance)
                for item in invoice.line_ids - line
                if "CBS" not in (item.name or "")
            )
            return values

        values = get_values()
        included = line.amount_tax_included - line.cbs_value
        old_tax.replaced_on = "2020-01-01"
        invoice.action_post()
        self.assertEqual(line.cbs_tax_id, old_tax.replaced_by_id)
        self.assertEqual(get_values(), values)
        self.assertAlmostEqual(line.amount_tax_included - line.cbs_value, included, 2)

    def test_vendor_bill_keeps_the_rate_of_the_partner(self):
        """The partner may still issue it with the replaced tax: the bill, and
        its return, keep the rate that was typed."""
        old_tax = self.env.ref("l10n_br_fiscal.tax_cbs_0_9")
        new_tax = old_tax.replaced_by_id
        operation = self.env.ref("l10n_br_fiscal.fo_compras")
        (operation | operation.return_fiscal_operation_id).line_ids.write(
            {
                "tax_classification_id": self.env.ref(
                    "l10n_br_fiscal.tax_classification_000001"
                ).id
            }
        )
        # 2027-01-01 at midnight UTC is still 2026 in Brazil
        self.env.user.tz = "UTC"
        bill = self.env["account.move"].create(
            {
                "move_type": "in_invoice",
                "partner_id": self.env.ref("l10n_br_base.res_partner_cliente1_sp").id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                "issuer": "partner",
                "document_number": "123",
                "document_serie": "1",
                "invoice_date": "2027-01-01",
                "fiscal_operation_id": operation.id,
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": self.product_a.id,
                            "price_unit": 100.0,
                            "fiscal_operation_id": operation.id,
                            "fiscal_operation_line_id": self.env.ref(
                                "l10n_br_fiscal.fo_compras_compras"
                            ).id,
                        },
                    )
                ],
            }
        )
        line = bill.invoice_line_ids
        self.assertEqual(line.cbs_tax_id, new_tax)
        line.cbs_tax_id = old_tax
        bill.action_post()
        self.assertEqual(line.cbs_tax_id, old_tax)
        reversal = (
            self.env["account.move.reversal"]
            .with_context(active_model="account.move", active_ids=bill.ids)
            .create({"journal_id": bill.journal_id.id})
            .reverse_moves()
        )
        refund = self.env["account.move"].browse(reversal["res_id"])
        self.assertEqual(refund.invoice_line_ids.cbs_tax_id, old_tax)
        self.assertEqual(refund.invoice_line_ids.cbs_value, line.cbs_value)
