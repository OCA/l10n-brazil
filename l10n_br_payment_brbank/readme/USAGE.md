Issuing:

- Post a customer invoice whose payment mode generates boletos with a brbank
  provider: one transaction per open installment is created and registered at
  the bank. *Generate boletos* again only issues the installments without a
  live title.
- If the bank is unavailable, the transaction stays in draft with the reason
  and the reconciliation cron registers it later with the same idempotency key.
  If the bank refuses the data, the posting stops with the reason, naming the
  missing customer fields.
- An installment already past due is not sent: banks refuse an overdue boleto.
  Posting stops with the reason, and a transaction waiting for a retry goes to
  error instead of being retried forever.
- A title the bank has not confirmed yet (the Itaú Bolecode may answer "in
  progress") stays pending, takes no instruction and is not shown to the
  customer, until the reconciliation cron reads it as registered.
- The portal also offers the boleto PDF when the bank provides one.
- The *Boleto* button of the invoice and *Boleto PDF* of the transaction open the
  PDF in a new tab of the browser, without downloading it.

Following up, in the transaction:

- *Check at the bank* reads the title back and applies its status. The
  *Capture* button of `payment` does the same, and *Void* writes the title off.
- *Boleto actions* opens one dialog: choose what to do, fill only what that
  action needs and send it to the bank. It lists only what the bank declares
  (the BB and the Sicredi do not protest, the C6 only extends the due date). A
  command the bank refuses stays recorded as rejected, with the reason.
- For BTG Pactual, the *Refresh Token* of the provider changes by itself after
  the calls to the bank: the provider keeps the last token the bank returned.
- *Invoicing > Customers > Boleto Instructions* lists every instruction, and
  *Invoicing > Configuration > Payments > Bank Webhook Events* every event
  received (managers only).

From the invoice: the *Receivables* tab has a *Boleto actions* button on each
open installment, with the same dialog: extend the due date, grant a rebate,
protest, write off at the bank, or issue a new boleto.
After the bank accepts:

- Due date extension: the due date of the installment and of the invoice change.
  A due date changed at the bank itself (its site or app) reaches the installment
  and the invoice on the next check, with a message, when the bank returns it.
- Rebate: a credit note without taxes and without a fiscal document is posted on
  the *Rebate Account* of the provider and reconciled with the installment. If
  Odoo cannot post it, the instruction stays accepted, the reason goes to the
  invoice and an activity asks the salesperson (or the sender, when the
  salesperson has no access to invoices) to do it by hand.
- Write-off: the invoice only receives a message. The title remains open, since
  the customer still owes the amount. The boleto leaves the invoice and the
  portal at once, even when the bank (the BB) reports it only on the next day.
- New boleto: the current boleto is written off at the bank (when still open
  there) and a new one is registered for the open amount, due on the new date,
  with or without fine and interest. The installment moves to that date. The new
  title is checked before the write-off, so missing customer data stops it with
  nothing done at the bank; if the bank keeps the old boleto, no new one is
  issued.

Automatic write-off: a boleto leaves the bank, after the commit, when its
installment is fully paid by other means (cash, a Pix to the company key) and
when the invoice is reset to draft or canceled; posting again issues new
boletos. If the bank is unavailable, the reconciliation cron sends it later.
Before writing off, the title is read back: one paid at the bank in the meantime
is not written off, and if the installment was also paid by other means, the
invoice receives a message and an activity (the customer paid twice).

Automatic rebate: when part of an installment is settled by other means (a
payment, a credit note), a rebate of that amount is sent to the bank after the
commit, so the boleto charges only the open amount. No credit note is posted:
the open amount is already lower. Only the first rebate of a boleto goes by
itself, since the banks disagree on a second one (some replace the rebate,
others add to it); a second partial payment, a bank without rebate or a rebate
the bank refuses leaves a message and an activity on the invoice, to issue a new
boleto from the boleto actions.

Received outside the bank: some banks (the Inter) let the issuer mark a boleto as
received on their site, when the customer paid by other means. The boleto is closed
with no money in the bank account, so the payment never goes to the journal of the
bank. It goes to the *Journal for Receipts Outside the Bank* of the provider; while
that journal is empty, the installment stays open and the invoice receives a message
and an activity. If the installment was already settled in Odoo, only the boleto is
closed. It needs brbank 0.0.27 or later: older versions report it as paid at the
bank.

Santander: a boleto the bank reports as written off, with no write-off sent from
Odoo, is not canceled: it may have been paid by Pix. The transaction stays open
with *Review Needed* filled, and the invoice receives a message and an activity.

Return files (CNAB): a module that reads a return file of an account that also
uses the API can call `payment.transaction._brbank_notify_cnab_occurrence(
nosso_numero, company)`: the transaction is found by its nosso numero and read
back from the bank, so the file and the API never settle the same title twice.

Paying by other means: while an installment has a live boleto or Pix charge,
the transaction is authorized and `account_payment` hides the *Pay* button of
the invoice. Register such a payment with *Pay* in the invoice list or by
reconciling the bank statement; once the installment is fully paid, its boleto
is written off at the bank by itself (see *Automatic write-off*).
