1. Open *Accounting > Configuration > Payment Providers* and open *PagBank
   (PagSeguro)*.
2. Fill the *API Token* (PagBank account: *Vendas Online > Integracoes >
   Token*) and set the state to *Test* (PagBank sandbox) or *Enabled*.
3. Optionally fill the *Soft Descriptor* (the name on the card statement, up to
   17 characters).
4. Choose the *3D Secure* mode. *When the issuer supports it* authenticates the
   payer if possible and goes on if not; *Required* refuses a card that was not
   authenticated. PagBank must have 3DS enabled for the account.
5. Create an installment plan in the *Card Installments* tab (see
   `payment_installment`). The interest of an option paid by the customer is sent
   to PagBank as the interest of the buyer (`amount.fees.buyer.interest`).

**Webhook.** PagBank notifies the address
`https://<your server>/payment/pagseguro/webhook`, sent with each order. It is
only sent when the base URL of the server is https. The notification is accepted
if its `x-authenticity-token` header is the SHA-256 of `{API token}-{body}`.

**Invoices.** To issue a charge per installment when an invoice is posted, set
the provider in the payment mode, turn on *Generate boletos on invoice* and pick,
in the provider, whether the installments are charged with boleto or Pix.
