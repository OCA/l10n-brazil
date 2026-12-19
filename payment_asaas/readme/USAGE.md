**Installments.** The installment selector of *Payment Installments* appears in
the card form. The module sends `installmentCount` and `totalValue` (what the
payer pays, with the interest the provider adds); Asaas splits it. The interest
paid by the company is not added to the total. The first charge is the provider
reference of the transaction and the installment id is kept in
*Asaas Installment*; the webhooks of all the installments land on the same
transaction.

**3D Secure.** The browser sends the device data and Asaas answers with a
challenge URL when the issuing bank asks for one. The payer is redirected to the
bank and, afterwards, to the payment status page, which shows the payment as
pending until the webhook confirms or refuses it. Without a challenge the
payment is processed at once.

**Saved cards.** When the payer chooses to save the card, the token returned by
Asaas is stored with the Asaas customer it belongs to (Asaas only accepts it in
payments of that customer). A saved card is charged in a single installment.

**Refunds.** From the transaction, *Refund* sends the refund to Asaas: a payment
in installments is refunded through the installment plan. A refund done in the
Asaas panel on a single payment is recorded on the transaction by webhook.

**Manual capture.** With *Capture Amount Manually* on the provider the card is
only pre-authorized; capture it from the transaction. Asaas releases a
pre-authorization that is not captured by itself when its validity ends.

**Boleto and Pix** of Asaas go through `l10n_br_payment_brbank`.
