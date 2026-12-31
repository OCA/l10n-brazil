# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from datetime import date, datetime
from decimal import Decimal
from unittest.mock import patch

from brbank.erros import Indisponivel
from brbank.extrato import CapacidadeExtrato, PosicaoConta
from freezegun import freeze_time

from odoo.exceptions import UserError, ValidationError
from odoo.tests import tagged
from odoo.tools import mute_logger

from .common import StatementCommon, make_transaction
from .fake_statement import FAKE_STATEMENT, STATE, FakeStatementAdapter

PROVIDER_LOGGER = (
    "odoo.addons.account_statement_import_online.models.online_bank_statement_provider"
)
# Not in the demo data: l10n_br_base refuses a second partner with the same CPF.
CPF = "12345678909"


@tagged("post_install", "-at_install")
@freeze_time("2026-10-20 15:00:00")
class TestStatementProvider(StatementCommon):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.connection = cls._create_connection(
            adapter=FAKE_STATEMENT,
            company_id=cls.company.id,
            extra_config='{"cooperativa": "0001", "carteira": "1"}',
        )
        cls.provider = cls._create_provider(cls.connection)

    def _pull(self, since, until):
        # Midnight in Sao Paulo (UTC-3).
        self.provider._pull(
            datetime.combine(since, datetime.min.time()).replace(hour=3),
            datetime.combine(until, datetime.min.time()).replace(hour=3),
        )

    def test_service_available(self):
        services = dict(self.env["online.bank.statement.provider"].values_service())
        self.assertIn("brbank", services)

    def test_pull_reads_the_bank_once(self):
        STATE["opening"] = Decimal("100.00")
        STATE["transactions"] = [
            make_transaction(date(2026, 10, 5), "50.10"),
            make_transaction(date(2026, 10, 5), "-20.05", name="Fee"),
            make_transaction(date(2026, 10, 7), "1000"),
        ]
        self._pull(date(2026, 10, 5), date(2026, 10, 8))
        lines = self._statement_lines()
        self.assertEqual(
            [(line.date, line.amount, line.payment_ref) for line in lines],
            [
                (date(2026, 10, 5), 50.10, "Pix received"),
                (date(2026, 10, 5), -20.05, "Fee"),
                (date(2026, 10, 7), 1000.0, "Pix received"),
            ],
        )
        statements = lines.statement_id.sorted("name")
        self.assertEqual(
            [
                (s.name, s.balance_start, s.balance_end_real, s.is_complete)
                for s in statements
            ],
            [
                ("FKB/2026-10-05", 100.0, 130.05, True),
                ("FKB/2026-10-07", 130.05, 1130.05, True),
            ],
        )
        # Four daily periods, one read of two pages.
        self.assertEqual([call[3] for call in STATE["calls"]], [None, "2"])
        account = STATE["calls"][0][0]
        self.assertEqual(
            (account.agencia, account.conta, account.digito), ("0001", "1234567", "8")
        )
        config = STATE["configs"][0]
        self.assertEqual(config.ambiente, "sandbox")
        self.assertEqual(config.client_id, "client-id")
        self.assertEqual(config.client_secret, "client-secret")
        self.assertEqual(config.cooperativa, "0001")

    def test_pull_again_skips_what_is_imported(self):
        STATE["transactions"] = [make_transaction(date(2026, 10, 5), "50")]
        self._pull(date(2026, 10, 5), date(2026, 10, 6))
        STATE["transactions"].append(make_transaction(date(2026, 10, 5), "70"))
        self._pull(date(2026, 10, 5), date(2026, 10, 6))
        lines = self._statement_lines()
        self.assertEqual(lines.mapped("amount"), [50.0, 70.0])
        self.assertEqual(len(lines.statement_id), 1)

    def test_equal_transactions_of_a_day(self):
        STATE["transactions"] = [
            make_transaction(date(2026, 10, 5), "-9.90", name="Fee") for _i in range(3)
        ]
        for _i in range(2):
            self._pull(date(2026, 10, 5), date(2026, 10, 6))
        lines = self._statement_lines()
        self.assertEqual(len(lines), 3)
        self.assertEqual(len(set(lines.mapped("unique_import_id"))), 3)

    def test_monthly_statement(self):
        self.provider.statement_creation_mode = "monthly"
        STATE["opening"] = Decimal("0")
        STATE["transactions"] = [
            make_transaction(date(2026, 10, 5), "50"),
            make_transaction(date(2026, 10, 6), "70"),
        ]
        self._pull(date(2026, 10, 6), date(2026, 10, 7))
        statement = self._statement_lines().statement_id
        self.assertEqual(statement.name, "FKB/2026-10-01")
        self.assertEqual(statement.balance_start, 0.0)
        self.assertEqual(statement.balance_end_real, 120.0)
        # The whole month, never beyond today.
        self.assertEqual(
            STATE["calls"][0][1:3], (date(2026, 10, 1), date(2026, 10, 20))
        )

    def test_balances_that_do_not_match_are_not_used(self):
        STATE.update({"opening": Decimal("100"), "closing": Decimal("999")})
        STATE["transactions"] = [make_transaction(date(2026, 10, 5), "50")]
        self._pull(date(2026, 10, 5), date(2026, 10, 6))
        statement = self._statement_lines().statement_id
        self.assertEqual(statement.balance_start, 0.0)
        self.assertEqual(statement.balance_end_real, 50.0)

    def test_current_balance(self):
        STATE["position"] = PosicaoConta(
            disponivel="850.10",
            bloqueado="150.00",
            bloqueado_judicial="100.00",
            limite="1000",
        )
        self._pull(date(2026, 10, 5), date(2026, 10, 6))
        self.assertRecordValues(
            self.provider,
            [
                {
                    "brbank_balance_date": datetime(2026, 10, 20, 15),
                    "brbank_available_balance": 850.10,
                    "brbank_blocked_balance": 150.0,
                    "brbank_court_blocked_balance": 100.0,
                    "brbank_credit_limit": 1000.0,
                    "brbank_currency_id": self.company.currency_id.id,
                }
            ],
        )

    @mute_logger(
        "odoo.addons.l10n_br_account_statement_import_online_brbank.models"
        ".online_bank_statement_provider"
    )
    def test_statement_without_the_current_balance(self):
        STATE["transactions"] = [make_transaction(date(2026, 10, 5), "50")]
        STATE["position_error"] = Indisponivel("balance down")
        self._pull(date(2026, 10, 5), date(2026, 10, 6))
        self.assertEqual(len(self._statement_lines()), 1)
        self.assertFalse(self.provider.brbank_balance_date)

    def test_bank_without_current_balance(self):
        capabilities = CapacidadeExtrato.LANCAMENTOS | CapacidadeExtrato.SALDO
        with patch.object(FakeStatementAdapter, "capacidades_extrato", capabilities):
            self._pull(date(2026, 10, 5), date(2026, 10, 6))
        self.assertFalse(self.provider.brbank_balance_date)

    def test_scheduled_pull(self):
        STATE["transactions"] = [make_transaction(date(2026, 10, 19), "50")]
        providers = self.env["online.bank.statement.provider"]
        providers.search([("id", "!=", self.provider.id)]).active = False
        self.provider.write(
            {
                "last_successful_run": datetime(2026, 10, 19, 14, 0),
                "next_run": datetime(2026, 10, 20, 14, 30),
            }
        )
        providers._scheduled_pull()
        self.assertEqual(
            STATE["calls"][0][1:3], (date(2026, 10, 19), date(2026, 10, 20))
        )
        self.assertEqual(self._statement_lines().mapped("amount"), [50.0])
        status = self.connection.sync_status_ids.filtered(
            lambda s: s.domain == "statement"
        )
        self.assertEqual(status.state, "ok")

    @mute_logger(PROVIDER_LOGGER)
    def test_bank_error(self):
        STATE["error"] = Indisponivel("HTTP 429")
        with self.assertRaisesRegex(UserError, "HTTP 429"):
            self._pull(date(2026, 10, 5), date(2026, 10, 6))
        self.provider.with_context(scheduled=True)._pull(
            datetime(2026, 10, 5, 3), datetime(2026, 10, 6, 3)
        )
        status = self.connection.sync_status_ids.filtered(
            lambda s: s.domain == "statement"
        )
        self.assertEqual(status.state, "error")
        self.assertIn("HTTP 429", status.message)
        self.assertIn("HTTP 429", self.provider.message_ids[0].body)
        self.assertFalse(self._statement_lines())

    def test_partner_of_the_counterpart(self):
        partner = self.env["res.partner"].create({"name": "Customer", "vat": CPF})
        day = date(2026, 10, 5)
        STATE["transactions"] = [
            make_transaction(day, "1", contrapartida_documento=CPF, complemento="Ana"),
            make_transaction(day, "2", contrapartida_documento="***.456.789-**"),
            make_transaction(day, "3", contrapartida_documento="11144477735"),
        ]
        self._pull(day, date(2026, 10, 6))
        lines = self._statement_lines()
        self.assertEqual(lines[0].partner_id, partner)
        self.assertEqual(lines[0].payment_ref, "Pix received - Ana")
        self.assertFalse(lines[1:].partner_id)
        # Two partners with the same document: nobody chooses for the user.
        partner.with_context(disable_allow_cnpj_multi_ie=True).copy({"vat": CPF})
        STATE["transactions"] = [
            make_transaction(day, "4", contrapartida_documento=CPF)
        ]
        self._pull(day, date(2026, 10, 6))
        self.assertFalse(self._statement_lines()[-1].partner_id)

    def test_missing_configuration(self):
        self.provider.bank_connection_id = False
        with self.assertRaisesRegex(UserError, "bank connection"):
            self._pull(date(2026, 10, 5), date(2026, 10, 6))
        self.provider.bank_connection_id = self.connection
        self.bank_account.write(
            {"transactional_acc_type": False, "acc_number_dig": False}
        )
        with self.assertRaisesRegex(UserError, "check digit"):
            self._pull(date(2026, 10, 5), date(2026, 10, 6))
        self.bank_account.acc_number_dig = "8"
        self.connection.client_id = False
        with self.assertRaisesRegex(UserError, "client_id"):
            self._pull(date(2026, 10, 5), date(2026, 10, 6))
        self.assertFalse(STATE["calls"])

    def test_connection_of_the_provider(self):
        with self.assertRaisesRegex(UserError, "cannot read bank statements"):
            self.provider.bank_connection_id = self._create_connection(
                company_id=self.company.id
            )
        other = self.env["res.company"].create({"name": "Other Company"})
        with self.assertRaisesRegex(ValidationError, "different companies"):
            self.provider.bank_connection_id = self._create_connection(
                adapter=FAKE_STATEMENT, company_id=other.id
            )

    def test_archived_connection(self):
        self.connection.active = False
        with self.assertRaisesRegex(UserError, "archived"):
            self._pull(date(2026, 10, 5), date(2026, 10, 6))

    def test_other_services(self):
        self.provider.service = "dummy"
        self._pull(date(2026, 10, 5), date(2026, 10, 6))
        self.assertFalse(STATE["calls"])
