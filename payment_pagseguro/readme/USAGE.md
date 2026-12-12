**Installments.** The payer picks the number of installments on the payment form.
The transaction sends it to PagBank (`installments`). When the interest is paid by
the customer through the issuer or the gateway, the amount of the charge is the
amount plus the interest, and the interest is sent in
`charges.amount.fees.buyer.interest`. When the company bears the interest, or
charges it itself, the amount of the charge is the amount and no fee is sent.

**3D Secure.** The page asks PagBank for a session, authenticates the card holder
with the PagBank SDK (the challenge, if the issuer asks for one, is shown by the
SDK) and sends the id of the authentication with the order. The result
(authenticated or not) is kept on the transaction.

**Pix and boleto.** The payer chooses Pix or boleto on the payment form. The
transaction stays pending with the Pix code or the digitable line, which the
status page and the invoice portal show, and it is settled by the notification of
PagBank.

**Invoices.** An invoice posted with a payment mode of this provider gets one
transaction per open installment. If one of them fails, the charges already
issued for the invoice are canceled and the invoice is not posted.

**Capture and refund.** With manual capture the card is only authorized, and the
transaction is captured or voided from the backend. A full refund gives back what
the payer paid, interest included; a partial refund gives back the amount asked.
