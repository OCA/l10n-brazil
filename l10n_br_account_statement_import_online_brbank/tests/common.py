# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from decimal import Decimal
from unittest.mock import patch

from brbank import registro
from brbank.extrato import LancamentoExtrato, Sinal

from odoo.tests import TransactionCase

from odoo.addons.l10n_br_bank_connection.tests.common import ConnectionCommon

from .fake_statement import (
    FAKE_STATEMENT,
    FakeChargeAdapter,
    FakeStatementAdapter,
    reset_state,
)


def make_transaction(day, amount, name="Pix received", **values):
    amount = Decimal(str(amount))
    data = {
        "banco": "fake_statement",
        "id_lancamento": f"{day}|{amount}|{name}",
        "data": day,
        "valor": abs(amount),
        "sinal": Sinal.CREDITO if amount > 0 else Sinal.DEBITO,
        "descricao": name,
    }
    data.update(values)
    return LancamentoExtrato(**data)


class StatementCommon(ConnectionCommon, TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls._setup_connection()
        # The same bank in the two registries: charge and statement.
        registro.registrar_adapter(FAKE_STATEMENT, FakeChargeAdapter)
        cls.addClassCleanup(lambda: registro._manuais.pop(FAKE_STATEMENT, None))
        statement_class = registro.obter_classe_extrato
        cls.startClassPatcher(
            patch.object(
                registro,
                "obter_classe_extrato",
                lambda name: FakeStatementAdapter
                if name == FAKE_STATEMENT
                else statement_class(name),
            )
        )
        cls.company = cls.env["res.company"].create({"name": "Statement Company"})
        cls.env.user.write(
            {"company_ids": [(4, cls.company.id)], "company_id": cls.company.id}
        )
        cls.env = cls.env(
            context=dict(cls.env.context, allowed_company_ids=cls.company.ids)
        )
        bank = cls.env["res.bank"].create({"name": "Fake Bank", "code_bc": "077"})
        cls.bank_account = cls.env["res.partner.bank"].create(
            {
                "partner_id": cls.company.partner_id.id,
                "company_id": cls.company.id,
                "bank_id": bank.id,
                "bra_number": "0001",
                "acc_number": "1234567",
                "acc_number_dig": "8",
                "transactional_acc_type": "checking",
            }
        )
        cls.company.account_journal_suspense_account_id = cls.env[
            "account.account"
        ].create(
            {
                "name": "Bank Suspense",
                "code": "999901",
                "account_type": "asset_current",
                "company_ids": [(6, 0, cls.company.ids)],
            }
        )
        cls.journal = cls.env["account.journal"].create(
            {
                "name": "Fake Bank Journal",
                "code": "FKB",
                "type": "bank",
                "company_id": cls.company.id,
                "bank_account_id": cls.bank_account.id,
            }
        )

    def setUp(self):
        super().setUp()
        reset_state()

    @classmethod
    def _create_provider(cls, connection, **values):
        return cls.env["online.bank.statement.provider"].create(
            dict(
                {
                    "journal_id": cls.journal.id,
                    "service": "brbank",
                    "tz": "America/Sao_Paulo",
                    "bank_connection_id": connection.id,
                },
                **values,
            )
        )

    @classmethod
    def _statement_lines(cls):
        return cls.env["account.bank.statement.line"].search(
            [("journal_id", "=", cls.journal.id)], order="date, id"
        )
