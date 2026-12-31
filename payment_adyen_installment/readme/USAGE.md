1. On the Adyen provider, open the *Card Installments* tab and create a plan (see
   *Payment Installments*). The account must be a Brazilian Adyen account with
   installments enabled.
2. The payer picks the installments on the payment form; the payment request
   sends them in `installments.value`.
3. The transaction gets the authorization code (`authCode`) and the card brand
   returned by Adyen.
