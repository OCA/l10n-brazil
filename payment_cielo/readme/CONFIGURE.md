Using this module requires a Cielo E-commerce account. The `MerchantId` and
`MerchantKey` credentials are secret and are given by Cielo when the account is
opened.

Go to *Invoicing > Configuration > Payment Providers > Cielo* and fill in:

- **Merchant Id** and **Merchant Key**;
- **Soft Descriptor**: the name shown on the card statement of the customer
  (Cielo truncates it to 13 characters).

While the provider is in *Test Mode* the Cielo sandbox is used (with the same
credentials); set it to *Enabled* to reach production. Cielo settles in
BRL only.

**Installments.** Create an installment plan on the *Card Installments* tab of the
provider (module `payment_installment`). The interest paid by the customer is
sent to Cielo as `ByIssuer` (the issuer charges the payer; Cielo receives the
amount without interest). Interest-free installments, the interest absorbed by
the company and the surcharge added by the store are sent as `ByMerchant`. Cielo
only takes Diners, Discover and JCB in a single installment, and the minimum
installment of `ByMerchant` is BRL 5.00.

**3DS** (tab *Cielo*). Choose *Authenticate when possible* or *Required*, and
fill in the `ClientId` and `ClientSecret` of the 3DS credentials (obtained on
the Cielo site), the establishment code (EC), the merchant name and the MCC
registered at Cielo. With *Required* a card that 3DS did not authenticate is not
charged. With *Authenticate when possible* it is, and the chargeback risk stays
with the store. The checkout must be served over HTTPS, and a
Content-Security-Policy must allow the MPI host in `frame-src`. The sandbox
credentials of 3DS are in the Cielo documentation.

**Pix and boleto** (tab *Cielo*). Choose the Pix modality active for the CNPJ at
Cielo (`Cielo2` for new integrations) and the bank of the boleto (`Bradesco2` or
`BancoDoBrasil3`). The data of the assignor (name, CNPJ and street) come from the
company of the provider. To issue a charge for each installment of an invoice,
use the provider in a payment mode with *Generate boletos on invoice* and pick
what is issued in *Invoice Installments Charged By*.

**Webhook.** In the Cielo back office, register
`https://<your domain>/payment/cielo/webhook` as the notification URL (status
change). The notification only carries the `PaymentId`: the payment is queried
on Cielo. Cielo does not sign the notification, so none is validated.
