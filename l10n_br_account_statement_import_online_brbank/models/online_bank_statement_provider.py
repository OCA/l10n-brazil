# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import json
import logging
import re
from collections import Counter
from datetime import date, datetime, time, timedelta

from brbank import registro
from brbank.pagamento import ContaBancaria
from pydantic import ValidationError as BrbankValidationError

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

_logger = logging.getLogger(__name__)

SERVICE = "brbank"
# Key of the context with the statement read once for all the periods of a pull.
PULL_CONTEXT = "l10n_br_brbank_statement_pull"
TAX_ID = re.compile(r"\d{11}|[0-9A-Z]{12}\d{2}")


def _digits(value):
    return re.sub(r"\D", "", value or "")


class OnlineBankStatementProvider(models.Model):
    _inherit = "online.bank.statement.provider"

    bank_connection_id = fields.Many2one(
        comodel_name="l10n_br_bank_connection.connection",
        domain=lambda self: [
            ("adapter", "in", registro.listar_adapters_extrato()),
        ],
        ondelete="restrict",
        help="Connection with the credentials of the bank API.",
    )
    brbank_currency_id = fields.Many2one(
        comodel_name="res.currency", compute="_compute_brbank_currency_id"
    )
    brbank_balance_date = fields.Datetime(string="Balance Date", readonly=True)
    brbank_available_balance = fields.Monetary(
        string="Available Balance",
        currency_field="brbank_currency_id",
        readonly=True,
    )
    brbank_blocked_balance = fields.Monetary(
        string="Blocked Balance",
        currency_field="brbank_currency_id",
        readonly=True,
        help="Everything the bank blocked in the account, by court order or not.",
    )
    brbank_court_blocked_balance = fields.Monetary(
        string="Blocked by Court Order",
        currency_field="brbank_currency_id",
        readonly=True,
    )
    brbank_credit_limit = fields.Monetary(
        string="Credit Limit",
        currency_field="brbank_currency_id",
        readonly=True,
    )

    @api.depends("journal_id")
    def _compute_brbank_currency_id(self):
        for provider in self:
            journal = provider.journal_id
            provider.brbank_currency_id = (
                journal.currency_id or journal.company_id.currency_id
            )

    @api.model
    def _get_available_services(self):
        return super()._get_available_services() + [
            (SERVICE, "Brazilian Banks (brbank)")
        ]

    @api.constrains("service", "journal_id", "bank_connection_id")
    def _check_bank_connection(self):
        for provider in self.filtered(lambda p: p.service == SERVICE):
            connection = provider.bank_connection_id.sudo()
            if not connection:
                continue
            connection._l10n_br_bank_statement_adapter_class()
            if connection.company_id != provider.journal_id.company_id:
                raise ValidationError(
                    _(
                        "The bank connection %(connection)s and the journal "
                        "%(journal)s belong to different companies.",
                        connection=connection.name,
                        journal=provider.journal_id.name,
                    )
                )

    def _pull(self, date_since, date_until):
        """Read the bank once for all the statements of a pull.

        Banks limit the calls (Inter: 10 per minute), and the pull asks for the
        transactions of each statement: one per day, by default.
        """
        brbank = self.filtered(lambda provider: provider.service == SERVICE)
        debug_data = super(OnlineBankStatementProvider, self - brbank)._pull(
            date_since, date_until
        )
        for provider in brbank:
            until = provider._get_statement_date_since(
                provider._utc_to_provider_tz(date_until)
            )
            # The last statement goes beyond the date asked.
            until += provider._get_statement_date_step()
            pull = {"last_day": until.date() - timedelta(days=1)}
            provider = provider.with_context(**{PULL_CONTEXT: pull})
            debug_data += super(OnlineBankStatementProvider, provider)._pull(
                date_since, date_until
            )
            provider._brbank_update_position()
        return debug_data

    def _brbank_update_position(self):
        """Current balance of the account. A failure does not undo the pull."""
        self.ensure_one()
        try:
            position = self.bank_connection_id.sudo()._l10n_br_bank_statement_position(
                self._brbank_account()
            )
        except UserError as error:
            _logger.warning(
                "Balance of the journal %s not updated: %s", self.journal_id.id, error
            )
            return
        if position is not None:
            self.write(
                {
                    "brbank_balance_date": fields.Datetime.now(),
                    "brbank_available_balance": position.disponivel,
                    "brbank_blocked_balance": position.bloqueado or 0,
                    "brbank_court_blocked_balance": position.bloqueado_judicial or 0,
                    "brbank_credit_limit": position.limite or 0,
                }
            )

    def _log_provider_exception(
        self, exception, statement_date_since, statement_date_until
    ):
        if self.service == SERVICE and self.bank_connection_id:
            self.bank_connection_id.sudo()._l10n_br_bank_sync_report(
                "statement", False, str(exception)
            )
        return super()._log_provider_exception(
            exception, statement_date_since, statement_date_until
        )

    def _obtain_statement_data(self, date_since, date_until):
        self.ensure_one()
        if self.service != SERVICE:
            return super()._obtain_statement_data(date_since, date_until)
        return self._brbank_obtain_statement_data(date_since, date_until)

    def _brbank_obtain_statement_data(self, date_since, date_until):
        self.ensure_one()
        if not self.bank_connection_id:
            raise UserError(
                _(
                    "Choose the bank connection in the online bank statement provider "
                    "of the journal %s.",
                    self.journal_id.name,
                )
            )
        first_day = self._utc_to_provider_tz(date_since).date()
        # date_until is exclusive.
        last_day = self._utc_to_provider_tz(date_until).date() - timedelta(days=1)
        transactions, opening = self._brbank_statement(first_day, last_day)
        lines = [
            self._brbank_prepare_line(transaction, import_id)
            for transaction, import_id in transactions
            if first_day <= transaction.data <= last_day
        ]
        if opening is None:
            return lines, {}

        def total(since, until):
            return sum(
                transaction.valor_assinado
                for transaction, _import_id in transactions
                if since <= transaction.data <= until
            )

        # The opening balance is the one of the first day read.
        start = opening + total(date.min, first_day - timedelta(days=1))
        return lines, {
            "balance_start": start,
            "balance_end_real": start + total(first_day, last_day),
        }

    def _brbank_statement(self, first_day, last_day):
        """Transactions with their import ids and opening balance, read from the bank
        once per pull: banks limit the calls, and a pull has a period per day."""
        pull = self.env.context.get(PULL_CONTEXT)
        if pull is None:
            return self._brbank_read_statement(first_day, last_day)
        if "statement" not in pull:
            pull["statement"] = self._brbank_read_statement(first_day, pull["last_day"])
        return pull["statement"]

    def _brbank_read_statement(self, first_day, last_day):
        self.ensure_one()
        today = self._utc_to_provider_tz(fields.Datetime.now()).date()
        last_day = min(last_day, today)
        if first_day > last_day:
            return [], None
        connection = self.bank_connection_id.sudo()
        transactions, opening, closing = connection._l10n_br_bank_statement_read(
            self._brbank_account(), first_day, last_day
        )
        # Two equal transactions of a day have the same id: number the repeated ones.
        # The days are always read whole, so the count does not change.
        seen = Counter()
        numbered = []
        for transaction in transactions:
            seen[transaction.id_lancamento] += 1
            count = seen[transaction.id_lancamento]
            suffix = f"-{count}" if count > 1 else ""
            numbered.append((transaction, f"{transaction.id_lancamento}{suffix}"))
        # On a day that is not a business day a bank may return the balance with the
        # transactions of the next days: only use balances that match.
        total = sum(transaction.valor_assinado for transaction in transactions)
        if opening is None or closing is None or opening + total != closing:
            _logger.info(
                "Statement of the journal %s from %s to %s without the balances of the "
                "bank: they do not match the transactions.",
                self.journal_id.id,
                first_day,
                last_day,
            )
            opening = None
        return numbered, opening

    def _brbank_account(self):
        """brbank account of the bank account of the journal."""
        self.ensure_one()
        bank_account = self.journal_id.bank_account_id
        bank = bank_account.bank_id
        try:
            return ContaBancaria(
                agencia=_digits(bank_account.bra_number),
                conta=_digits(bank_account.acc_number),
                digito=(bank_account.acc_number_dig or "").strip().upper(),
                compe=_digits(bank.code_bc) or None,
                ispb=_digits(bank.ispb_number) or None,
                poupanca=bank_account.transactional_acc_type == "saving",
            )
        except BrbankValidationError as error:
            raise UserError(
                _(
                    "Fill in the branch, the number and the check digit of the bank "
                    "account of the journal %s.",
                    self.journal_id.name,
                )
            ) from error

    def _brbank_prepare_line(self, transaction, import_id):
        self.ensure_one()
        label = [transaction.descricao]
        if transaction.complemento and transaction.complemento != transaction.descricao:
            label.append(transaction.complemento)
        partner = self._brbank_partner(transaction.contrapartida_documento)
        midnight = datetime.combine(transaction.data, time.min)
        # Keys read by the receipt of account_payment_order_api. As JSON text, the
        # way Enterprise keeps the field.
        details = {
            "id": transaction.identificador,
            "datetime": transaction.momento and str(transaction.momento),
            "name": transaction.contrapartida_nome,
            "vat": transaction.contrapartida_documento,
            "bank": transaction.contrapartida_banco,
        }
        return {
            "date": self._provider_tz_to_utc(midnight),
            "amount": float(transaction.valor_assinado),
            "payment_ref": " - ".join(label),
            "ref": transaction.documento,
            "transaction_type": transaction.historico,
            "partner_id": partner.id,
            "unique_import_id": import_id,
            "raw_data": json.dumps(
                transaction.resposta_bruta, ensure_ascii=False, default=str
            ),
            "transaction_details": json.dumps(
                {key: value for key, value in details.items() if value},
                ensure_ascii=False,
            ),
        }

    def _brbank_partner(self, tax_id):
        """The only partner with the CNPJ or CPF of the counterpart, if any."""
        self.ensure_one()
        partners = self.env["res.partner"]
        tax_id = re.sub(r"[^0-9A-Z]", "", (tax_id or "").upper())
        # Some banks mask the CPF.
        if not TAX_ID.fullmatch(tax_id):
            return partners
        partners = partners.search(
            [
                ("cnpj_cpf_stripped", "=", tax_id),
                ("company_id", "in", (False, self.company_id.id)),
            ]
        ).commercial_partner_id
        # A transfer between accounts of the company has no partner.
        if len(partners) != 1 or partners == self.company_id.partner_id:
            return partners.browse()
        return partners
