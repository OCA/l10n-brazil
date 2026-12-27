1.  At the bank, allow the API credential to read statements (at Inter, the
    statement and balance permission of the integration).
2.  In *Invoicing > Configuration > Bank Connections*, have the connection of the
    bank working.
3.  In the bank journal, fill in the bank account with branch, number and check
    digit.
4.  In *Invoicing > Configuration > Online Bank Statement Providers*, create a
    provider for the journal, with the service *Brazilian Banks (brbank)*, the
    timezone America/Sao_Paulo and the bank connection.

If the journal already has statements imported from files (OFX, CNAB), pull only
from the day after the last one: the transactions of a file have other import
IDs, and would come in twice.

A reconciliation model that matches invoices with *Auto-validate* settles an
invoice as soon as the transaction comes in, when the partner and the amount
match, even without the number of the invoice in the label. To review the
matches before they settle anything, turn *Auto-validate* off.
