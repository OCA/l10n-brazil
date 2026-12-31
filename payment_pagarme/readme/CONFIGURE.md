1. Go to *Accounting > Configuration > Payment Providers > Pagar.me*.
2. Fill the **Public Key** (`pk_...`) and the **Secret Key** (`sk_...`) of the
   Pagar.me dashboard. Test and live have their own keys; the API address is
   the same.
3. Choose the **3D Secure** mode: *Off*, *Authenticate when possible* (a card
   or issuer that cannot authenticate is charged without it) or *Required*
   (only transactions with liability shift, status Y, are charged).
4. Set the Pix expiration, the days to the due date of a checkout boleto and
   what is issued for the installments of an invoice (boleto or Pix).
5. Register the webhook in the Pagar.me dashboard, pointing to
   `https://<your-odoo>/payment/pagarme/webhook`, for the events
   `order.paid`, `charge.paid`, `charge.refunded`, `charge.payment_failed` and
   `chargeback.received`. The documentation does not describe a signature, so
   the module reads the order back from the API with the secret key and uses
   that answer, never the body of the webhook.
6. Add installment plans (*Card Installment Plans*) for the card and link
   them to the provider. Register the 3DS domain in the dashboard when asked.
7. To issue boletos or Pix when an invoice is posted, create a payment mode
   with *Generate boletos on invoice* and this provider.
