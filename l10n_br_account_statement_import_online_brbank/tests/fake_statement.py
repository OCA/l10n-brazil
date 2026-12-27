# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""Fake statement adapter, registered in the brbank registry by the tests only."""

from dataclasses import dataclass, field
from datetime import timedelta

from brbank.extrato import (
    AdapterExtrato,
    CapacidadeExtrato,
    PaginaExtrato,
    PosicaoConta,
    SaldoExtrato,
    TipoSaldo,
)

from odoo.addons.l10n_br_bank_connection.tests.fake_bank import FakeAdapter

FAKE_STATEMENT = "conn_test_fake_statement"
STATE = {}


def reset_state():
    STATE.clear()
    STATE.update(
        {
            "configs": [],
            "calls": [],
            "transactions": [],
            "opening": None,
            "closing": None,
            "error": None,
            "position": None,
            "position_error": None,
        }
    )


reset_state()


@dataclass
class FakeChargeConfig:
    """The charge API of the bank: it has settings the statement API has not."""

    conta: str
    client_id: str
    client_secret: str = field(repr=False)
    ambiente: str = "producao"
    cooperativa: str | None = None
    carteira: str | None = None


class FakeChargeAdapter(FakeAdapter):
    def __init__(self, config: FakeChargeConfig, *, client=None):
        self.config = config


@dataclass
class FakeStatementConfig:
    conta: str
    client_id: str
    client_secret: str = field(repr=False)
    ambiente: str = "producao"
    cooperativa: str | None = None


class FakeStatementAdapter(AdapterExtrato):
    """Two transactions per page; the balances come with the first one."""

    banco = "fake_statement"
    capacidades_extrato = (
        CapacidadeExtrato.LANCAMENTOS
        | CapacidadeExtrato.SALDO
        | CapacidadeExtrato.POSICAO
    )

    def __init__(self, config: FakeStatementConfig, *, client=None):
        STATE["configs"].append(config)

    async def aclose(self):
        pass

    async def listar_lancamentos(self, conta, desde, ate, cursor=None):
        STATE["calls"].append((conta, desde, ate, cursor))
        if STATE["error"] is not None:
            raise STATE["error"]
        found = [t for t in STATE["transactions"] if desde <= t.data <= ate]
        position = int(cursor or 0)
        balances = []
        if not cursor and STATE["opening"] is not None:
            before = sum(
                t.valor_assinado for t in STATE["transactions"] if t.data < desde
            )
            until = sum(
                t.valor_assinado for t in STATE["transactions"] if t.data <= ate
            )
            closing = STATE["closing"]
            balances = [
                SaldoExtrato(
                    data=desde - timedelta(days=1),
                    tipo=TipoSaldo.ANTERIOR,
                    valor=STATE["opening"] + before,
                ),
                SaldoExtrato(
                    data=ate,
                    tipo=TipoSaldo.FINAL,
                    valor=STATE["opening"] + until if closing is None else closing,
                ),
            ]
        return PaginaExtrato(
            lancamentos=tuple(found[position : position + 2]),
            saldos=tuple(balances),
            cursor_proximo=str(position + 2) if len(found) > position + 2 else None,
        )

    async def consultar_posicao(self, conta):
        if STATE["position_error"] is not None:
            raise STATE["position_error"]
        return STATE["position"] or PosicaoConta(disponivel=0)
