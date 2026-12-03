1. Go to *Accounting > Configuration > Payment Providers*, open **Getnet** and
   fill the *Client ID* and *Client Secret* (the OAuth2 credentials Getnet gives
   to the merchant) and the *Seller ID*. The *Test Mode* uses
   `api-homologacao.getnet.com.br`; the *Enabled* state uses `api.getnet.com.br`.
2. Activate the payment methods you sell (card brands, Pix, boleto) and the
   installment plan of the card (see *Payment Installments*).
3. Ask Getnet to register the notification address
   `https://<your site>/payment/getnet/webhook` for the events of your
   products (Pix, boleto and, if you use manual capture, card) and to release
   it in their firewall. The notification carries no signature: it is accepted
   only for the Seller ID of the provider, a known payment and the same amount.
   Tick *Confirm Notifications* to also ask Getnet for the payment before
   believing the notification (see the roadmap: not validated in the sandbox).
4. *Statement Descriptor*, *Boleto Due Days* and *Pix Validity* are optional.
   *Invoice Charge* says whether the installments of an invoice become boletos
   or Pix charges.
5. 3DS: fill *3DS Script URL* (the `getnet_3ds.js` that Getnet gives to the
   merchant) and *3DS Back-end URL* (the merchant service that answers the
   script) when the contract has 3DS Getnet.
6. For the invoices, create a payment mode with this provider and tick
   *Generate boletos on invoice*.
