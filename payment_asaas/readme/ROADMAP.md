- Asaas does not return the NSU nor the authorization code of the card (checked in the
  sandbox on 2026-11-28: the payment carries the brand, the last digits, the card token
  and the receipt URL only). Not confirmed in the Asaas documentation: whether
  `callbackUrl` accepts a query string (the reference goes in the path); the exact
  `refunds` answer of the installment refund.
- Asaas takes a partial refund of a card payment only from the day after the payment;
  on the same day it answers with an error that the module shows as is. A full refund
  works on the same day.
- The 3D Secure challenge cannot be tested in the Asaas sandbox (all payments are
  approved there), so only the answers documented by Asaas are simulated.
- Void of a pre-authorization (there is no such request in the API) and manual
  capture of a payment in installments.
- A refund done in the Asaas panel on a payment in installments is only logged on
  the transaction, because the webhook comes once per installment.
- A refund in Odoo is sent for the amount of the transaction: the interest paid
  by the payer is only returned by a full refund.
- Saving a card without a charge (validation) with
  `/v3/creditCard/tokenizeCreditCard`.
- Debit card, which Asaas only accepts in its own invoice page.
- Boleto and Pix (see `l10n_br_payment_brbank`).
