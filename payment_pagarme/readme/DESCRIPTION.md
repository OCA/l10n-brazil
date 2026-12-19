Payment provider for [Pagar.me](https://pagar.me) (Stone group), API v5, for
Brazilian e-commerce:

- credit card in installments, tokenized in the browser with the public key
  (the server only sees the token), with optional 3D Secure 2.x;
- Pix and boleto at the checkout;
- one boleto or Pix per open installment when an invoice is posted;
- refund (full or partial), manual capture and void;
- webhook that reads the order back from the API before changing anything.
