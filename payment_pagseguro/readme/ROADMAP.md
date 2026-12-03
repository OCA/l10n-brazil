- Saved cards (tokenization) are not offered.
- External 3D Secure (the authentication made by another service) is not sent.
- The installment options come from the plan of `payment_installment`. They are
  not read from the PagBank fee table (`GET /charges/fees/calculate`), so the
  plan must follow the rates of the PagBank account.
- The fine and the interest of a boleto are not sent to PagBank.
- Debit card is not offered.
- Partial capture is not supported.
- PagBank does not give the 44 digit barcode of the boleto, only the digitable
  line.
