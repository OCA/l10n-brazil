# Copyright (C) 2022 - Engenere (<https://engenere.one>).
# @author Antônio S. Pereira Neto <neto@engenere.one>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestPaymentOrderOutboundPIX(AccountTestInvoicingCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.chart_template = "generic_coa"
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.company_data["company"]
        if hasattr(cls.company, "_localization_use_documents"):
            cls.env["account.journal"].search([]).l10n_latam_use_documents = False
        cls.env.user.company_id = cls.company.id
        cls.res_partner_bank_model = cls.env["res.partner.bank"]
        cls.payment_mode_model = cls.env["account.payment.mode"]
        cls.payment_order_model = cls.env["account.payment.order"]
        cls.payment_line_model = cls.env["account.payment.line"]
        cls.res_partner_pix_model = cls.env["res.partner.pix"]
        cls.bank_001 = cls.env.ref("l10n_br_base.res_bank_001")
        cls.res_partner_pix_model.create(
            {
                "partner_id": cls.partner_a.id,
                "key_type": "phone",
                "key": "+50372424737",
            }
        )
        cls.outbound_payment_method = cls.env.ref(
            "l10n_br_account_payment_order.payment_mode_type_cnab240_out"
        )
        cls.pix_mode = cls.payment_mode_model.create(
            {
                "bank_account_link": "variable",
                "name": "Pix Transfer",
                "company_id": cls.company.id,
                "payment_method_id": cls.outbound_payment_method.id,
                "payment_mode_domain": "pix_transfer",
                "payment_order_ok": True,
                "variable_journal_ids": cls.company_data["default_journal_bank"],
            }
        )
        cls.ted_mode = cls.payment_mode_model.create(
            {
                "bank_account_link": "variable",
                "name": "TED Transfer",
                "company_id": cls.company.id,
                "payment_method_id": cls.outbound_payment_method.id,
                "payment_mode_domain": "ted",
                "payment_order_ok": True,
                "variable_journal_ids": cls.company_data["default_journal_bank"],
            }
        )
        cls.invoice = cls.env["account.move"].create(
            {
                "partner_id": cls.partner_a.id,
                "move_type": "in_invoice",
                "ref": "Test Bill Invoice 1",
                "invoice_date": fields.Date.today(),
                "company_id": cls.company.id,
                "payment_mode_id": cls.pix_mode.id,
                "journal_id": cls.company_data["default_journal_purchase"].id,
                "invoice_line_ids": [
                    (
                        0,
                        0,
                        {
                            "product_id": cls.product_a.id,
                            "quantity": 1.0,
                            "price_unit": 300.0,
                        },
                    )
                ],
            }
        )
        # Make sure no other payment orders are in the DB
        cls.domain = [
            ("state", "=", "draft"),
            ("payment_type", "=", "outbound"),
            ("company_id", "=", cls.company.id),
        ]
        cls.payment_order_model.search(cls.domain).unlink()

    def test_pix_payment_order(self):
        # Open invoice
        self.invoice.action_post()
        # Add to payment order using the wizard
        self.env["account.invoice.payment.line.multi"].with_context(
            active_model="account.move", active_ids=self.invoice.ids
        ).create({}).run()

        payment_order = self.env["account.payment.order"].search(self.domain)
        self.assertEqual(len(payment_order), 1)

        self.assertEqual(
            payment_order.payment_line_ids.partner_pix_id.key, "+50372424737"
        )
        self.assertEqual(payment_order.payment_line_ids.pix_transfer_type, "pix_key")

        payment_order.write(
            {"journal_id": self.company_data["default_journal_bank"].id}
        )

        self.assertEqual(len(payment_order.payment_line_ids), 1)

        # Open payment order
        payment_order.draft2open()

    def test_payment_line_change_partner(self):
        payorder = self.payment_order_model.create(
            {"payment_mode_id": self.pix_mode.id}
        )
        payline = self.payment_line_model.create(
            {
                "communication_type": "normal",
                "partner_id": self.partner_a.id,
                "order_id": payorder.id,
            }
        )
        payline.partner_id_change()
        self.assertEqual(payline.partner_pix_id.key, "+50372424737")

        payline.partner_id = self.partner_b
        payline.partner_id_change()
        self.assertFalse(payline.partner_pix_id.key)
        with self.assertRaises(UserError):
            payline._check_pix_transfer_type()

    def test_pix_transfer_false_type(self):
        payorder = self.payment_order_model.create(
            {"payment_mode_id": self.ted_mode.id}
        )
        payline = self.payment_line_model.create(
            {
                "communication_type": "normal",
                "partner_id": self.partner_a.id,
                "order_id": payorder.id,
            }
        )
        payline.partner_id_change()
        payline._compute_pix_transfer_type()
        self.assertFalse(payline.pix_transfer_type)

    def test_pix_transfer_acc_type(self):
        self.res_partner_bank_model.create(
            {
                "bank_id": self.bank_001.id,
                "acc_number": "1278928 121268712 127",
                "partner_id": self.partner_b.id,
                "transactional_acc_type": "payment",
            }
        )
        payorder = self.payment_order_model.create(
            {"payment_mode_id": self.pix_mode.id}
        )
        payline = self.payment_line_model.create(
            {
                "communication_type": "normal",
                "partner_id": self.partner_b.id,
                "order_id": payorder.id,
            }
        )
        payline.partner_id_change()
        payline._compute_pix_transfer_type()
        self.assertEqual(payline.pix_transfer_type, "payment")

    def _create_pix_test_line(self, mode, partner):
        payorder = self.payment_order_model.create({"payment_mode_id": mode.id})
        payline = self.payment_line_model.create(
            {
                "communication_type": "normal",
                "partner_id": partner.id,
                "order_id": payorder.id,
            }
        )
        payline.partner_id_change()
        return payline

    def test_pix_transfer_type_multiple_non_pix_lines(self):
        """Every line of a recordset must get pix_transfer_type assigned."""
        lines = self._create_pix_test_line(
            self.ted_mode, self.partner_a
        ) | self._create_pix_test_line(self.ted_mode, self.partner_a)
        self.assertEqual(len(lines), 2)
        lines.invalidate_recordset(["pix_transfer_type"])
        self.assertEqual(lines.mapped("pix_transfer_type"), [False, False])

    def test_pix_transfer_type_mixed_lines(self):
        """A non-PIX line must not stop the compute for the following PIX lines."""
        ted_line = self._create_pix_test_line(self.ted_mode, self.partner_a)
        pix_line = self._create_pix_test_line(self.pix_mode, self.partner_a)
        lines = ted_line | pix_line
        lines.invalidate_recordset(["pix_transfer_type"])
        self.assertEqual(lines.mapped("pix_transfer_type"), [False, "pix_key"])
        # Opposite order, plus a third non-PIX line at the end
        lines = (
            pix_line
            | ted_line
            | self._create_pix_test_line(self.ted_mode, self.partner_a)
        )
        lines.invalidate_recordset(["pix_transfer_type"])
        self.assertEqual(lines.mapped("pix_transfer_type"), ["pix_key", False, False])

    def test_service_type_only_for_vendor_bill(self):
        """A journal entry must not send an empty service type to the line."""
        self.invoice.action_post()
        order = self.payment_order_model.create({"payment_mode_id": self.pix_mode.id})
        payable = "liability_payable"
        bill_line = self.invoice.line_ids.filtered(lambda r: r.account_type == payable)
        self.assertEqual(
            bill_line._prepare_payment_line_vals(order)["service_type"], "20"
        )
        entry = self.env["account.move"].create(
            {
                "move_type": "entry",
                "journal_id": self.company_data["default_journal_misc"].id,
                "line_ids": [
                    Command.create(
                        {
                            "account_id": self.company_data[
                                "default_account_expense"
                            ].id,
                            "debit": 300.0,
                        }
                    ),
                    Command.create(
                        {
                            "account_id": self.company_data[
                                "default_account_payable"
                            ].id,
                            "partner_id": self.partner_a.id,
                            "credit": 300.0,
                        }
                    ),
                ],
            }
        )
        entry.action_post()
        entry_line = entry.line_ids.filtered(lambda r: r.account_type == payable)
        entry_line.payment_mode_id = self.pix_mode
        self.assertNotIn("service_type", entry_line._prepare_payment_line_vals(order))

    def _create_payment_line_wizard(self, mode):
        order = self.payment_order_model.create({"payment_mode_id": mode.id})
        return (
            self.env["account.payment.line.create"]
            .with_context(active_model="account.payment.order", active_id=order.id)
            .create({"date_type": "move", "payment_mode": "any"})
        )

    def test_payment_line_create_rejected_lines(self):
        """The wizard only proposes rejected lines when allowed."""
        self.pix_mode.cnab_config_id = self.env["l10n_br_cnab.config"].create(
            {"name": "PIX CNAB", "payment_method_id": self.outbound_payment_method.id}
        )
        self.invoice.action_post()
        payable = self.invoice.line_ids.filtered(
            lambda line: line.account_type == "liability_payable"
        )
        payable.cnab_state = "not_accepted"
        wizard = self._create_payment_line_wizard(self.pix_mode)
        wizard.populate()
        self.assertNotIn(payable, wizard.move_line_ids)
        wizard.allow_rejected = True
        wizard.populate()
        self.assertIn(payable, wizard.move_line_ids)

    def test_payment_line_create_without_cnab_config(self):
        """Orders without CNAB config do not get the CNAB state filter."""
        self.invoice.action_post()
        payable = self.invoice.line_ids.filtered(
            lambda line: line.account_type == "liability_payable"
        )
        payable.cnab_state = "added"
        wizard = self._create_payment_line_wizard(self.ted_mode)
        wizard.populate()
        self.assertIn(payable, wizard.move_line_ids)
