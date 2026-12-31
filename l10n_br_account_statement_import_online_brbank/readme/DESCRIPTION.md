This module adds the Brazilian banks to the online bank statement providers
(`account_statement_import_online`, of
[OCA/bank-statement-import](https://github.com/OCA/bank-statement-import)): the
statements come from the API of the bank, without files.

The bank is read by the [brbank](https://github.com/kmee/brbank) library, with the
credentials of the bank connection (`l10n_br_bank_connection`), the same that
charge, DDA and payments use.

Banks: Banco do Brasil, Inter, Itaú and Sicoob.

- A pull reads the bank once for all its statements.
- Each transaction is imported once, even when a period is read again, and
  equal transactions of the same day are kept apart.
- The opening and closing balances of the bank go to the statement when they
  match its transactions.
- The partner comes from the CNPJ or CPF of the counterpart, when only one
  partner has it.
- The provider shows the current balance, what is blocked and the credit limit, when
  the API of the bank informs them (Inter, for now).
