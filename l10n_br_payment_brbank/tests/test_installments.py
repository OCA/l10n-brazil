# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import timedelta
from decimal import Decimal
from unittest import skipUnless
from unittest.mock import patch

from brbank import Capacidade, Encargos, StatusCanonico
from brbank.erros import Duplicado, Indisponivel, Validacao

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged

from odoo.addons.l10n_br_bank_connection.models.connection import (
    capability_flag_labels,
)

from .common import BrbankTransactionCase, in_days
from .fake_bank import FakeAdapter

# The negativation at registration comes after brbank 0.0.24.
HAS_NEGATIVATION = "negativacao_dias" in Encargos.model_fields


@tagged("post_install", "-at_install")
class TestBrbankInstallments(BrbankTransactionCase):
    def test_one_transaction_per_installment(self):
        invoice = self._create_invoice()
        txs = self._brbank_txs(invoice)
        self.assertEqual(len(txs), 3)
        self.assertEqual(txs.move_line_id, invoice.due_line_ids)
        self.assertEqual(
            txs.mapped("amount"),
            invoice.due_line_ids.sorted("date_maturity").mapped(
                "amount_residual_currency"
            ),
        )
        self.assertEqual(set(txs.mapped("state")), {"authorized"})
        self.assertTrue(all(txs.mapped("provider_reference")))
        self.assertTrue(all(txs.mapped("digitable_line")))
        self.assertTrue(all(txs.mapped("pix_copia_cola")))
        self.assertTrue(all(txs.mapped("txid")))
        self.assertEqual(len(set(txs.mapped("brbank_idempotency_key"))), 3)
        self.assertEqual([call[0] for call in self.bank["calls"]].count("registrar"), 3)

    def test_title_sent_to_the_bank(self):
        invoice = self._create_invoice()
        first = self._brbank_txs(invoice)[0]
        title = self._bank_title(first)
        self.assertEqual(title["valor"], Decimal("300.00"))
        self.assertEqual(title["vencimento"], first.move_line_id.date_maturity)
        self.assertEqual(title["pagador_documento"], "98016373000155")
        titulo = first._brbank_prepare_titulo()
        self.assertEqual(titulo.encargos.multa_percentual, Decimal("2"))
        self.assertEqual(titulo.encargos.juros_mensal_percentual, Decimal("1"))

    def test_generate_again_is_idempotent(self):
        invoice = self._create_invoice()
        invoice.generate_boletos()
        invoice.generate_boletos()
        self.assertEqual(len(self._brbank_txs(invoice)), 3)

    def test_canceled_installment_gets_a_new_title(self):
        invoice = self._create_invoice()
        originals = self._brbank_txs(invoice)
        first = originals[0]
        first.action_brbank_write_off()
        self.assertEqual(first.state, "cancel")
        invoice.generate_boletos()
        new = self._brbank_txs(invoice) - originals
        self.assertEqual(len(new), 1)
        self.assertEqual(new.state, "authorized")
        self.assertEqual(new.move_line_id, first.move_line_id)
        self.assertNotEqual(new.brbank_idempotency_key, first.brbank_idempotency_key)

    def test_second_installment_paid_first(self):
        invoice = self._create_invoice()
        first, second, third = self._brbank_txs(invoice)
        self._set_bank_status(second, StatusCanonico.LIQUIDADO, Decimal("300.00"))
        second._brbank_sync_from_bank()
        self.assertEqual(second.state, "done")
        self.assertTrue(second.payment_id)
        self.assertTrue(second.move_line_id.reconciled)
        self.assertFalse(first.move_line_id.reconciled)
        self.assertFalse(third.move_line_id.reconciled)
        self.assertEqual(first.state, "authorized")
        self.assertAlmostEqual(invoice.amount_residual, 700.0)

    def test_paid_with_interest(self):
        invoice = self._create_invoice()
        first = self._brbank_txs(invoice)[0]
        self._set_bank_status(first, StatusCanonico.LIQUIDADO, Decimal("310.50"))
        first._brbank_sync_from_bank()
        self.assertEqual(first.state, "done")
        self.assertAlmostEqual(first.payment_id.amount, 310.50)
        self.assertTrue(first.move_line_id.reconciled)
        self.assertAlmostEqual(invoice.amount_residual, 700.0)

    def test_foreign_currency_invoice_charged_in_reais(self):
        company_currency = self.env.company.currency_id
        other = self.env.ref("base.EUR")
        if other == company_currency:
            other = self.env.ref("base.USD")
        other.active = True
        self.env["res.currency.rate"].create(
            {"currency_id": other.id, "name": in_days(-30), "rate": 0.2}
        )
        invoice = self._create_invoice(post=False)
        invoice.currency_id = other
        invoice.action_post()
        txs = self._brbank_txs(invoice)
        self.assertEqual(txs.currency_id, company_currency)
        self.assertAlmostEqual(sum(txs.mapped("amount")), 5000.0)
        first = txs[0]
        self.assertEqual(
            self._bank_title(first)["valor"], Decimal(f"{first.amount:.2f}")
        )
        self._set_bank_status(
            first, StatusCanonico.LIQUIDADO, Decimal(f"{first.amount:.2f}")
        )
        first._brbank_sync_from_bank()
        self.assertEqual(first.state, "done")
        self.assertTrue(first.move_line_id.reconciled)

    def test_protest_days_reach_the_title(self):
        capabilities = FakeAdapter.capacidades | Capacidade.PROTESTO_NO_REGISTRO
        with patch.object(FakeAdapter, "capacidades", capabilities):
            self.payment_mode.payment_boleto_protest_days = 3
            tx = self._brbank_txs(self._create_invoice())[0]
            self.assertEqual(tx._brbank_prepare_titulo().encargos.protesto_dias, 3)

    def test_protest_days_refused_for_a_bank_without_it(self):
        with self.assertRaises(ValidationError):
            self.payment_mode.payment_boleto_protest_days = 3

    def test_waived_fees_keep_the_protest(self):
        """The protest is not a charge: a boleto issued without fees keeps it."""
        capabilities = FakeAdapter.capacidades | Capacidade.PROTESTO_NO_REGISTRO
        with patch.object(FakeAdapter, "capacidades", capabilities):
            self.payment_mode.payment_boleto_protest_days = 3
            tx = self._brbank_txs(self._create_invoice())[0]
            tx.brbank_waive_fees = True
            fees = tx._brbank_prepare_titulo().encargos
        self.assertEqual(fees.protesto_dias, 3)
        self.assertFalse(fees.multa_percentual)

    @skipUnless(HAS_NEGATIVATION, "brbank without the negativation at registration")
    def test_negativation_days_reach_the_title(self):
        capabilities = FakeAdapter.capacidades | Capacidade.NEGATIVACAO_NO_REGISTRO
        with patch.object(FakeAdapter, "capacidades", capabilities):
            self.payment_mode.payment_boleto_negativation_days = 15
            tx = self._brbank_txs(self._create_invoice())[0]
            tx.brbank_waive_fees = True
            fees = tx._brbank_prepare_titulo().encargos
        self.assertEqual(fees.negativacao_dias, 15)
        self.assertIsNone(fees.protesto_dias)

    def test_negativation_days_refused_for_a_bank_without_it(self):
        with self.assertRaises(ValidationError):
            self.payment_mode.payment_boleto_negativation_days = 15

    @skipUnless(HAS_NEGATIVATION, "brbank without the negativation at registration")
    def test_protest_or_negativation(self):
        capabilities = (
            FakeAdapter.capacidades
            | Capacidade.PROTESTO_NO_REGISTRO
            | Capacidade.NEGATIVACAO_NO_REGISTRO
        )
        with patch.object(FakeAdapter, "capacidades", capabilities):
            self.payment_mode.payment_boleto_protest_days = 3
            with self.assertRaises(ValidationError):
                self.payment_mode.payment_boleto_negativation_days = 15

    @skipUnless(HAS_NEGATIVATION, "brbank without the negativation at registration")
    def test_capabilities_listed_on_the_provider(self):
        labels = capability_flag_labels(self.env)
        self.assertIn(Capacidade.PROTESTO_NO_REGISTRO, labels)
        self.assertIn(Capacidade.NEGATIVACAO_NO_REGISTRO, labels)

    def test_waived_fees_take_no_interest(self):
        """A boleto issued without fine and interest takes none, even paid late."""
        tx = self._brbank_txs(self._create_invoice())[0]
        late = tx.due_date + timedelta(days=40)
        self.assertGreater(tx._boleto_max_interest(tx.move_line_id, late), 0.0)
        tx.write(
            {"boleto_penalty": 0.0, "boleto_interest": 0.0, "brbank_waive_fees": True}
        )
        self.assertEqual(tx._boleto_max_interest(tx.move_line_id, late), 0.0)

    def test_bank_unavailable_keeps_the_draft(self):
        self.bank["register_error"] = Indisponivel("banco respondeu HTTP 503")
        invoice = self._create_invoice()
        txs = self._brbank_txs(invoice)
        self.assertEqual(len(txs), 3)
        self.assertEqual(set(txs.mapped("state")), {"draft"})
        self.assertFalse(any(txs.mapped("provider_reference")))
        keys = txs.mapped("brbank_idempotency_key")
        self.bank["register_error"] = None
        self.env["payment.transaction"]._cron_brbank_reconcile()
        self.assertEqual(set(txs.mapped("state")), {"authorized"})
        self.assertEqual(txs.mapped("brbank_idempotency_key"), keys)

    def test_bank_refuses_the_title(self):
        self.bank["register_error"] = Validacao("valor minimo do boleto")
        invoice = self._create_invoice(post=False)
        with self.assertRaisesRegex(UserError, "valor minimo do boleto"):
            invoice.action_post()

    def test_missing_federal_state_named_as_such(self):
        """The missing federal state has a label of its own: "State" is also the
        label of the status fields of the module, and shares their translation."""
        tx = self._brbank_txs(self._create_invoice())[0]
        self.partner.state_id = False
        with self.assertRaisesRegex(UserError, "Federal State"):
            tx._brbank_prepare_payer()

    def test_duplicate_reads_the_title_back(self):
        invoice = self._create_invoice(post=False)
        installment = invoice.due_line_ids[:1]
        invoice.action_post()
        tx = self._brbank_txs(invoice).filtered(lambda t: t.move_line_id == installment)
        reference = tx.provider_reference
        tx.write({"provider_reference": False, "state": "draft"})
        self.bank["register_error"] = Duplicado("ja existe", id_banco=reference)
        self.assertTrue(tx._brbank_register())
        self.assertEqual(tx.provider_reference, reference)
        self.assertEqual(tx.state, "authorized")
        self.assertIn(("consultar", reference), self.bank["calls"])

    def test_missing_customer_data_without_personal_data(self):
        self.partner.write({"zip": False})
        with self.assertRaises(UserError) as error:
            self._create_invoice()
        message = str(error.exception)
        # English source or the pt_BR translation, depending on the database.
        self.assertTrue("ZIP code" in message or "CEP" in message, message)
        self.assertNotIn("98016373000155", message)
        self.assertNotIn("11.444.777", message)
        self.assertNotIn("Cliente Boleto", message)
