1. In Asaas, create the API key of the account (the sandbox and the production
   accounts are independent and have different keys).
2. In *Accounting > Configuration > Payment Providers*, open **Asaas** and fill
   the **API Key** and a **Webhook Token** of your choice. *Test Mode* talks to
   `api-sandbox.asaas.com`, *Enabled* to `api.asaas.com`.
3. In Asaas (*Integrations > Webhooks*), create a webhook that points to the
   **Webhook URL** shown on the provider, with the same token as the
   **authentication token**, in the sequential mode, and the payment events:
   `PAYMENT_CONFIRMED`, `PAYMENT_RECEIVED`, `PAYMENT_AUTHORIZED`,
   `PAYMENT_REFUNDED`, `PAYMENT_PARTIALLY_REFUNDED`, `PAYMENT_REFUND_IN_PROGRESS`,
   `PAYMENT_CREDIT_CARD_CAPTURE_REFUSED`,
   `PAYMENT_CREDIT_CARD_THREE_D_SECURE_CHALLENGE_FAILED`,
   `PAYMENT_REPROVED_BY_RISK_ANALYSIS`, `PAYMENT_DELETED` and the chargeback
   events. Notifications without the token are refused.
4. 3D Secure is enabled by Asaas per production account, on request to their
   support; untick **3D Secure** on the provider while it is not enabled. In the
   sandbox every payment is approved and there is no challenge.
5. Saving cards needs the tokenization enabled by Asaas in production (it works
   in the sandbox).
6. Create an installment plan (*Payment Installments*) for the card payment
   methods and link it to the provider. Asaas accepts up to 21 installments for
   Visa and Mastercard and 12 for the other brands; the module refuses a card
   above its limit. The currency is BRL only.
7. The payer needs a CPF or CNPJ, e-mail, zip code and phone on the contact:
   Asaas requires them to process a card.
