# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from unittest.mock import AsyncMock, patch

from brbank import StatusCanonico
from brbank.erros import Indisponivel, Validacao

from odoo.exceptions import UserError
from odoo.tests import tagged

from ..models import boleto_instruction
from ..models.payment_provider import (
    CREDENTIAL_REFUSAL_LIMIT_PARAM,
    CredenciaisRecusadas,
)
from .common import BrbankTransactionCase, in_days
from .fake_bank import FakeAdapter

SUMMARY = "Bank connection credentials refused"


def refusal():
    """The final refusal of the token endpoint, as brbank raises it."""
    return CredenciaisRecusadas(
        "credenciais recusadas ao obter token (HTTP 401, invalid_client)",
        status_http=401,
        erro_oauth="invalid_client",
        resposta_bruta={"error": "invalid_client"},
    )


@tagged("post_install", "-at_install")
class TestCredentialRefusal(BrbankTransactionCase):
    def setUp(self):
        super().setUp()
        if CredenciaisRecusadas is None:
            self.skipTest("brbank without CredenciaisRecusadas")
        self.env["ir.config_parameter"].sudo().set_param(
            CREDENTIAL_REFUSAL_LIMIT_PARAM, "3"
        )

    def _queued(self):
        return self.env["l10n_br.boleto.instruction"].search(
            [("state", "=", "draft"), ("idempotency_key", "!=", False)]
        )

    def _calls(self, kind):
        return [call for call in self.bank["calls"] if call[0] == kind]

    def _activities(self, invoice):
        return invoice.activity_ids.filtered(lambda a: a.summary == SUMMARY)

    def _messages(self, invoice):
        return " ".join(invoice.message_ids.mapped("body"))

    def _queued_write_off(self):
        """An invoice reset to draft queues the write-off of its boletos."""
        invoice = self._create_invoice()
        txs = self._brbank_txs(invoice)
        invoice.button_draft()
        queued = self._queued()
        self.assertEqual(queued.transaction_id, txs)
        return invoice, txs, queued

    def _refused_write_off(self):
        return patch.object(
            FakeAdapter, "baixar_titulo", new=AsyncMock(side_effect=refusal())
        )

    def test_refusal_keeps_the_write_off_queued(self):
        invoice, txs, queued = self._queued_write_off()
        with self._refused_write_off():
            queued._send_queued()
        self.assertEqual(queued.mapped("state"), ["draft"] * 3)
        self.assertEqual(queued.mapped("credential_refusals"), [1] * 3)
        message = queued[0].result_message
        connection = self.provider.brbank_connection_id
        self.assertIn(connection.display_name, message)
        self.assertIn("HTTP 401", message)
        self.assertIn("invalid_client", message)
        self.assertIn("1 of 3", message)
        self.assertEqual(txs.mapped("state"), ["authorized"] * 3)
        # No person asked yet, and the connection shows the refusal.
        self.assertFalse(self._activities(invoice))
        self.assertIn(connection.state, ("error", "needs_reconsent"))
        # The cron sends it again: counted once more, still queued.
        with self._refused_write_off():
            self.env["payment.transaction"]._cron_brbank_reconcile()
        self.assertEqual(queued.mapped("credential_refusals"), [2] * 3)
        self.assertEqual(queued.mapped("state"), ["draft"] * 3)
        # Fixed in time: the next round writes the boletos off.
        self.env["payment.transaction"]._cron_brbank_reconcile()
        self.assertEqual(queued.mapped("state"), ["done"] * 3)
        self.assertEqual(txs.mapped("state"), ["cancel"] * 3)

    def test_limit_stops_the_write_off_and_asks_a_person(self):
        invoice, txs, queued = self._queued_write_off()
        with self._refused_write_off():
            for _round in range(3):
                queued._send_queued()
        self.assertEqual(queued.mapped("state"), ["error"] * 3)
        self.assertEqual(queued.mapped("credential_refusals"), [3] * 3)
        self.assertEqual(txs.mapped("state"), ["authorized"] * 3)
        self.assertEqual(len(self._activities(invoice)), 3)
        messages = self._messages(invoice)
        self.assertIn("credentials refused", messages)
        self.assertIn("can still be paid", messages)
        self.assertIn(self.provider.brbank_connection_id.display_name, messages)
        # One request per instruction, not the generic write-off failure on top.
        self.assertNotIn("did not write off", messages)
        self.assertNotIn("Write it off at the bank", messages)
        # Stopped: the cron leaves it alone.
        calls = len(self._calls("baixar"))
        self.env["payment.transaction"]._cron_brbank_reconcile()
        self.assertEqual(len(self._calls("baixar")), calls)
        self.assertEqual(queued.mapped("state"), ["error"] * 3)
        # A person fixed the connection and sends it again.
        queued[0].action_send_again()
        self.assertEqual(queued[0].state, "done")
        self.assertEqual(queued[0].credential_refusals, 0)
        self.assertEqual(queued[0].transaction_id.state, "cancel")

    def test_send_again_only_after_refused_credentials(self):
        invoice, txs, queued = self._queued_write_off()
        instruction = queued[0]
        instruction.write({"state": "error", "result_message": "other"})
        with self.assertRaisesRegex(UserError, "refused credentials"):
            instruction.action_send_again()

    def test_unavailable_bank_is_not_counted(self):
        invoice, txs, queued = self._queued_write_off()
        with patch.object(
            FakeAdapter,
            "baixar_titulo",
            new=AsyncMock(side_effect=Indisponivel("fake: down")),
        ):
            for _round in range(4):
                queued._send_queued()
        self.assertEqual(queued.mapped("state"), ["draft"] * 3)
        self.assertEqual(queued.mapped("credential_refusals"), [0] * 3)
        self.assertFalse(self._activities(invoice))

    def test_paid_by_other_means_write_off_is_not_dropped(self):
        invoice = self._create_invoice()
        journal = self.env["account.journal"].search(
            [("type", "=", "cash"), ("company_id", "=", invoice.company_id.id)],
            limit=1,
        )
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=invoice.ids
        ).create(
            {"journal_id": journal.id, "amount": invoice.amount_residual}
        ).action_create_payments()
        queued = self._queued()
        self.assertEqual(len(queued), 3)
        with self._refused_write_off():
            queued._send_queued()
        self.assertEqual(queued.mapped("state"), ["draft"] * 3)
        self.assertNotIn("rejected", queued.mapped("state"))

    def test_manual_instruction_stays_queued(self):
        invoice = self._create_invoice()
        tx = self._brbank_txs(invoice)[0]
        self.bank["instruction_error"] = refusal()
        instruction = self.env["l10n_br.boleto.instruction"].create(
            {
                "transaction_id": tx.id,
                "command": "prorrogacao",
                "new_due_date": in_days(90),
            }
        )
        result = instruction.action_send()
        self.assertEqual(result["params"]["type"], "warning")
        self.assertEqual(instruction.state, "draft")
        self.assertTrue(instruction.idempotency_key)
        self.assertIn(instruction, self._queued())
        self.bank["instruction_error"] = None
        self._queued()._send_queued()
        self.assertEqual(instruction.state, "done")
        self.assertEqual(tx.due_date, in_days(90))

    # === REGISTRATION === #

    def test_refused_registration_on_post_tells_why(self):
        self.bank["register_error"] = refusal()
        invoice = self._create_invoice(post=False)
        with self.assertRaisesRegex(UserError, "invalid_client"):
            invoice.action_post()

    def test_refused_registration_stays_a_draft_until_the_limit(self):
        # Bank down on the post: drafts the cron registers later.
        self.bank["register_error"] = Indisponivel("fake: down")
        invoice = self._create_invoice()
        txs = self._brbank_txs(invoice)
        self.assertEqual(set(txs.mapped("state")), {"draft"})
        keys = txs.mapped("brbank_idempotency_key")
        self.bank["register_error"] = refusal()
        Transaction = self.env["payment.transaction"]
        Transaction._cron_brbank_reconcile()
        self.assertEqual(set(txs.mapped("state")), {"draft"})
        self.assertEqual(txs.mapped("brbank_credential_refusals"), [1] * 3)
        self.assertIn("invalid_client", txs[0].state_message)
        self.assertFalse(self._activities(invoice))
        Transaction._cron_brbank_reconcile()
        Transaction._cron_brbank_reconcile()
        self.assertEqual(set(txs.mapped("state")), {"error"})
        self.assertEqual(len(self._activities(invoice)), 3)
        self.assertIn("issue the boleto again", self._messages(invoice))
        self.assertEqual(txs.mapped("brbank_idempotency_key"), keys)

    def test_refused_registration_fixed_in_time(self):
        self.bank["register_error"] = Indisponivel("fake: down")
        invoice = self._create_invoice()
        txs = self._brbank_txs(invoice)
        self.bank["register_error"] = refusal()
        self.env["payment.transaction"]._cron_brbank_reconcile()
        self.bank["register_error"] = None
        self.env["payment.transaction"]._cron_brbank_reconcile()
        self.assertEqual(set(txs.mapped("state")), {"authorized"})

    # === WEBHOOK EVENTS === #

    def test_refused_credentials_keep_the_event_new(self):
        invoice = self._create_invoice()
        tx = self._brbank_txs(invoice)[0]
        event = self.env["l10n_br.brbank.event"].create(
            {
                "connection_id": self.provider.brbank_connection_id.id,
                "bank": "fake",
                "reference": tx.provider_reference,
                "event_type": StatusCanonico.LIQUIDADO.value,
            }
        )
        with patch.object(
            FakeAdapter, "consultar_titulo", new=AsyncMock(side_effect=refusal())
        ):
            event._brbank_process()
        self.assertEqual(event.state, "new")
        self.assertEqual(event.attempts, 1)
        event._brbank_process()
        self.assertEqual(event.state, "done")


@tagged("post_install", "-at_install")
class TestCredentialRefusalOldBrbank(BrbankTransactionCase):
    """brbank versions without CredenciaisRecusadas: the old behaviour."""

    def test_token_refusal_without_the_exception_is_final(self):
        invoice = self._create_invoice()
        tx = self._brbank_txs(invoice)[0]
        self.bank["instruction_error"] = Validacao(
            "credenciais recusadas ao obter token (HTTP 401)"
        )
        instruction = self.env["l10n_br.boleto.instruction"].create(
            {
                "transaction_id": tx.id,
                "command": "prorrogacao",
                "new_due_date": in_days(90),
            }
        )
        with patch.object(boleto_instruction, "CREDENTIAL_ERRORS", ()):
            result = instruction.action_send()
        self.assertEqual(result["params"]["type"], "danger")
        self.assertEqual(instruction.state, "rejected")
        self.assertEqual(instruction.credential_refusals, 0)
