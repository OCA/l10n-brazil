Payment provider for [Getnet](https://www.getnet.com.br) (Santander), the API
Getnet of Brazil (`api.getnet.com.br`, endpoints `/v1/...`).

- Credit card, with the installments of the payment form: the number of
  installments goes to Getnet and the interest is financed by the issuer or by the
  company, as the installment plan says.
- The card is tokenized by the server (`/v1/tokens/card`) and the transaction is
  authorized with the number token. The card number goes through the server only
  in that request and never to the log or the database.
- 3DS: the result of the 3DS Getnet authentication is sent with the payment, and
  a payment that waits for a challenge sends the payer to the challenge page.
- Pix and boleto, at the checkout and for each installment of an invoice posted
  with a payment mode that uses this provider.
- Notifications (webhook), refund of card payments, manual capture and void.
- A cron that asks Getnet for the payments still open, for the sites that cannot
  receive the notifications.
