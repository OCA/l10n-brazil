# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

import httpx
from brbank import registro
from brbank.erros import AdapterNaoEncontrado, ErroBrbank
from brbank.extrato import CapacidadeExtrato, TipoSaldo

from odoo import _, models
from odoo.exceptions import UserError

from odoo.addons.l10n_br_bank_connection.models.connection import (
    GENERIC_FIELDS,
    _normalize_cnpj,
)
from odoo.addons.l10n_br_bank_connection.utils import config as bank_config
from odoo.addons.l10n_br_bank_connection.utils.runner import run_in_dedicated_loop


class BankConnection(models.Model):
    _inherit = "l10n_br_bank_connection.connection"

    def _l10n_br_bank_statement_adapter_class(self):
        self.ensure_one()
        try:
            return registro.obter_classe_extrato(self.adapter)
        except AdapterNaoEncontrado as error:
            raise UserError(
                _("The bank adapter %s cannot read bank statements.", self.adapter)
            ) from error

    def _l10n_br_bank_statement_config(self, adapter_class):
        """Statement configuration: the credentials of the connection and the extra
        settings the statement API of the bank also has."""
        self.ensure_one()
        # Without bin_size, and from the database: the cache of a binary is per
        # bin_size.
        connection = self.sudo().with_context(bin_size=False)
        connection.invalidate_recordset(["certificate", "private_key"])
        config_cls = bank_config.config_class(adapter_class)
        keys = {key["name"]: key for key in bank_config.describe(config_cls)}
        generic = {
            "conta": f"odoo-connection-{connection.id}",
            "ambiente": "sandbox" if connection.environment == "test" else "producao",
            "cnpj_empresa": _normalize_cnpj(connection.cnpj),
        }
        for field_name, key in GENERIC_FIELDS.items():
            value = connection[field_name]
            if value and connection._fields[field_name].type == "binary":
                value = base64.b64decode(value)
            generic[key] = value
        if connection.certificate_id:
            generic["certificado_pem"], generic["chave_pem"] = (
                connection._l10n_br_bank_certificate_record_pems()
            )

        def known(field_name, secret):
            # The settings are of the charge API: the statement API has fewer.
            return {
                name: value
                for name, value in connection._l10n_br_bank_load_json(
                    field_name
                ).items()
                if name in keys and keys[name]["secret"] == secret
            }

        try:
            return bank_config.build(
                config_cls,
                generic,
                known("extra_config", False),
                known("secret_config", True),
            )
        except bank_config.ConfigError as error:
            details = ", ".join(error.missing + error.unknown + error.misplaced)
        except ErroBrbank as error:
            details = str(error)
        raise UserError(
            _(
                "Incomplete statement configuration of the connection %(name)s: "
                "%(details)s",
                name=connection.name,
                details=details,
            )
        )

    def _l10n_br_bank_statement_call(self, call):
        """Result of the coroutine function ``call``, that receives the adapter."""
        self.ensure_one()
        if not self.active:
            raise UserError(_("The bank connection %s is archived.", self.name))
        adapter_class = self._l10n_br_bank_statement_adapter_class()
        config = self._l10n_br_bank_statement_config(adapter_class)
        transport = self._l10n_br_bank_http_transport()

        async def run():
            kwargs = {}
            if transport is not None:
                kwargs["client"] = httpx.AsyncClient(transport=transport)
            adapter = adapter_class(config, **kwargs)
            try:
                return await call(adapter)
            finally:
                await adapter.aclose()

        try:
            return run_in_dedicated_loop(run)
        except ErroBrbank as error:
            raise UserError(
                _(
                    "The bank did not return the statement of the connection "
                    "%(name)s: %(error)s",
                    name=self.name,
                    error=error,
                )
            ) from error

    def _l10n_br_bank_statement_read(self, account, first_day, last_day):
        """Transactions of the period, and the balances before and after it.

        A balance the bank does not inform is None.
        """

        async def read(adapter):
            transactions, balances = [], []
            for since, until in adapter.dividir_periodo(first_day, last_day):
                cursor = None
                while True:
                    page = await adapter.listar_lancamentos(
                        account, since, until, cursor
                    )
                    transactions.extend(page.lancamentos)
                    balances.extend(page.saldos)
                    cursor = page.cursor_proximo
                    if cursor is None:
                        break
            return transactions, balances

        transactions, balances = self._l10n_br_bank_statement_call(read)
        self._l10n_br_bank_sync_report("statement", True)
        opening = [b.valor for b in balances if b.tipo is TipoSaldo.ANTERIOR]
        closing = [b.valor for b in balances if b.tipo is TipoSaldo.FINAL]
        return (
            transactions,
            opening[0] if opening else None,
            closing[-1] if closing else None,
        )

    def _l10n_br_bank_statement_position(self, account):
        """Current balance, with what is blocked and the credit limit.

        None when the API of the bank does not inform it.
        """
        adapter_class = self._l10n_br_bank_statement_adapter_class()
        if CapacidadeExtrato.POSICAO not in adapter_class.capacidades_extrato:
            return None
        return self._l10n_br_bank_statement_call(
            lambda adapter: adapter.consultar_posicao(account)
        )
