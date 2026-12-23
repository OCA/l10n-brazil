- Tokenization (saved cards) and recurring charges.
- Debit card, voucher and Google Pay.
- Split of payments between recipients.
- Interest financed by the issuer: the API has no field for it (see below);
  installments are always sent as merchant installments, with the interest of
  the payer added to the amount charged.
- 3DS from a third party authenticator (`mpi: third_party`).
- Signature check of the webhook, if Pagar.me documents one.
- Not confirmed in the documentation: the maximum number of installments, the
  acceptance of `installment_type` in the request (it only appears in answers)
  and the place of the billing address when a `card_token` is used (sent in
  `card.billing_address`).
