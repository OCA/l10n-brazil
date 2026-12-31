# Copyright (C) 2025 Diego Paradeda - KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import Command
from odoo.exceptions import UserError
from odoo.tests.common import tagged

from .common import AccountMoveBRCommon


@tagged("post_install", "-at_install")
class TestMoveWorkflow(AccountMoveBRCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.configure_normal_company_taxes()

        cls.move_out_venda = cls.init_invoice(
            "out_invoice",
            products=[cls.product_a],
            document_type=cls.env.ref("l10n_br_fiscal.document_55"),
            document_serie_id=cls.empresa_lc_document_55_serie_1,
            fiscal_operation=cls.env.ref("l10n_br_fiscal.fo_venda"),
            fiscal_operation_lines=[cls.env.ref("l10n_br_fiscal.fo_venda_venda")],
        )

    def test_change_states(self):
        document_id = self.move_out_venda.fiscal_document_id
        self.assertEqual(self.move_out_venda.state, "draft")
        self.assertEqual(document_id.state, "em_digitacao")
        self.move_out_venda.action_post()
        self.assertEqual(self.move_out_venda.state, "posted")
        fiscal_edi = self.env["ir.module.module"].search(
            [("name", "=", "l10n_br_fiscal_edi")]
        )
        if fiscal_edi and fiscal_edi.state == "installed":
            self.assertEqual(document_id.state, "a_enviar")
            self.move_out_venda.button_draft()
            self.assertEqual(self.move_out_venda.state, "draft")
            self.assertEqual(document_id.state, "em_digitacao")
            document_id.action_document_confirm()
            self.assertEqual(self.move_out_venda.state, "posted")
            self.assertEqual(document_id.state, "a_enviar")
            document_id.action_document_back2draft()
            self.assertEqual(self.move_out_venda.state, "draft")
            self.assertEqual(document_id.state, "em_digitacao")

    def test_authorized_document_locks_fiscal_but_not_accounting_edits(self):
        """An authorized NF-e survives move reset without becoming editable."""
        if not self.env["ir.module.module"].search_count(
            [("name", "=", "l10n_br_fiscal_edi"), ("state", "=", "installed")]
        ):
            self.skipTest("l10n_br_fiscal_edi is not installed")
        move = self.move_out_venda
        document = move.fiscal_document_id
        move.action_post()
        move.action_document_send()
        self.assertEqual(document.state_edoc, "autorizada")
        # Sending is state-aware and idempotent from the accounting document.
        move.action_document_send()
        self.assertEqual(document.state_edoc, "autorizada")

        move.button_cancel()
        move.button_draft()
        self.assertEqual(move.state, "draft")
        self.assertEqual(document.state_edoc, "autorizada")
        self.assertTrue(document.edoc_is_locked)
        document_number = document.document_number
        cfop = document.fiscal_line_ids.cfop_id

        # ORM synchronization may rewrite an identical related value.
        document.write(
            {
                "company_id": document.company_id.id,
                "proxy_company_id": document.company_id.id,
            }
        )
        with self.assertRaises(UserError):
            move.write({"document_number": "999999"})
        with self.assertRaises(UserError):
            move.invoice_line_ids.write({"price_unit": 1.0})
        with self.assertRaises(UserError):
            document.fiscal_line_ids.create(
                {
                    "document_id": document.id,
                    "fiscal_operation_id": document.fiscal_operation_id.id,
                }
            )
        with self.assertRaises(UserError):
            document.fiscal_line_ids.unlink()

        # The accountant can still correct accounting-only information.
        move.write({"ref": "Accounting-only correction"})
        self.assertEqual(move.ref, "Accounting-only correction")
        self.assertEqual(document.document_number, document_number)
        self.assertEqual(document.fiscal_line_ids.cfop_id, cfop)

    def test_post_gate_disabled_allows_document_waiting_for_send(self):
        self.assertFalse(self.move_out_venda.company_id.edoc_require_send_before_post)
        self.move_out_venda.action_post()
        self.assertEqual(self.move_out_venda.state, "posted")
        self.assertEqual(self.move_out_venda.state_edoc, "a_enviar")

    def test_post_gate_enabled_and_manager_bypass(self):
        move = self.move_out_venda
        move.company_id.edoc_require_send_before_post = True
        user = self.env["res.users"].create(
            {
                "name": "E-doc gate billing user",
                "login": "edoc_gate_billing_user",
                "company_id": move.company_id.id,
                "company_ids": [Command.set(move.company_id.ids)],
                "groups_id": [
                    Command.set(
                        [
                            self.env.ref("base.group_user").id,
                            self.env.ref("account.group_account_invoice").id,
                            self.env.ref("l10n_br_fiscal.group_user").id,
                        ]
                    )
                ],
            }
        )
        with self.assertRaises(UserError):
            move.with_user(user).action_post()
        self.assertEqual(move.state, "draft")
        self.assertEqual(move.state_edoc, "em_digitacao")

        # The common test user is a Billing Administrator and may bypass it.
        move.action_post()
        self.assertEqual(move.state, "posted")

    def test_document_deny(self):
        document_id = self.move_out_venda.fiscal_document_id
        self.assertEqual(self.move_out_venda.state, "draft")
        # Post the invoice, which confirms the document into 'open' state
        self.move_out_venda.action_post()
        # Trigger deny via FSM — the _after_document_deny callback
        # in l10n_br_account cancels the linked account.move
        document_id._trigger_fsm("action_deny")
        self.assertEqual(self.move_out_venda.state, "cancel")
        self.move_out_venda.button_draft()
        self.assertEqual(self.move_out_venda.state, "draft")
        self.assertEqual(document_id.state_edoc, "denegada")
        self.assertTrue(document_id.edoc_is_locked)
