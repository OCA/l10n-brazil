# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
"""The statement adapter of the Inter, with the bank simulated over HTTP."""

import json
from datetime import date, datetime

import httpx
from freezegun import freeze_time

from odoo.tests import tagged

from .common import StatementCommon


def inter_transaction(**values):
    return dict(
        {
            "idTransacao": "abc",
            "dataInclusao": "2026-10-05 10:00:00.000",
            "dataTransacao": "2026-10-05",
            "tipoTransacao": "PIX",
            "tipoOperacao": "C",
            "valor": "30.0",
            "titulo": "Pix recebido",
            "descricao": "Customer Name",
            "numeroDocumento": "001",
            "detalhes": {},
        },
        **values,
    )


@tagged("post_install", "-at_install")
@freeze_time("2026-10-20 15:00:00", ignore=["asyncio"])
class TestInterStatement(StatementCommon):
    def _bank(self, request):
        path = request.url.path
        if path.endswith("/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        self.paths.append(path)
        if path.endswith("/saldo"):
            balances = {"2026-10-04": 10.0, "2026-10-05": 109.5}
            day = request.url.params.get("dataSaldo")
            if not day:
                # Only without the date the bank informs what is blocked.
                return httpx.Response(
                    200,
                    json={
                        "disponivel": 80.0,
                        "bloqueadoCheque": 5.0,
                        "bloqueadoJudicialmente": 34.5,
                        "bloqueadoAdministrativo": 0,
                        "limite": 1000,
                    },
                )
            return httpx.Response(200, json={"disponivel": balances[day]})
        return httpx.Response(
            200,
            json={
                "ultimaPagina": True,
                "transacoes": [
                    inter_transaction(),
                    inter_transaction(
                        tipoTransacao="INVESTIMENTO",
                        tipoOperacao="D",
                        valor="120.50",
                        titulo="Investment",
                        descricao="CDB",
                    ),
                    inter_transaction(
                        dataInclusao="2026-10-05 17:34:05.663",
                        tipoOperacao="D",
                        valor="10.00",
                        descricao="Supplier",
                        detalhes={
                            "endToEndId": "E00416968202610051734abcdefghijk",
                            "nomeRecebedor": "Fictitious Supplier",
                            "cpfCnpjRecebedor": "98016373000155",
                            "nomeEmpresaRecebedor": "Fictitious Bank",
                        },
                    ),
                    inter_transaction(valor="200.0", descricao="Other Customer"),
                ],
            },
        )

    def test_pull(self):
        self.paths = []
        connection = self._create_connection(
            adapter="inter",
            company_id=self.company.id,
            extra_config='{"requisicoes_por_segundo": 1000}',
        )
        provider = self._create_provider(connection).with_context(
            brbank_http_transport=httpx.MockTransport(self._bank)
        )
        since, until = datetime(2026, 10, 5, 3), datetime(2026, 10, 5, 20)
        provider._pull(since, until)
        provider._pull(since, until)
        lines = self._statement_lines()
        self.assertEqual(sorted(lines.mapped("amount")), [-120.5, -10.0, 30.0, 200.0])
        self.assertEqual(set(lines.mapped("date")), {date(2026, 10, 5)})
        self.assertIn("Pix recebido - Customer Name", lines.mapped("payment_ref"))
        self.assertEqual(
            json.loads(lines.filtered(lambda x: x.amount == -10).transaction_details),
            {
                "id": "E00416968202610051734abcdefghijk",
                "datetime": "2026-10-05 17:34:05",
                "name": "Fictitious Supplier",
                "vat": "98016373000155",
                "bank": "Fictitious Bank",
            },
        )
        statement = lines.statement_id
        self.assertEqual(statement.balance_start, 10.0)
        self.assertEqual(statement.balance_end_real, 109.5)
        self.assertRecordValues(
            provider,
            [
                {
                    "brbank_available_balance": 80.0,
                    "brbank_blocked_balance": 39.5,
                    "brbank_court_blocked_balance": 34.5,
                    "brbank_credit_limit": 1000.0,
                }
            ],
        )
        # One statement, two balances and the current balance per pull.
        self.assertEqual(len(self.paths), 8)
