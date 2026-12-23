Payment provider for PagBank (formerly PagSeguro), on the PagBank Orders API.

- Credit card, with installments and 3D Secure. The card is encrypted in the
  browser with the PagBank SDK, so the card number never reaches the server.
- Pix and boleto at the checkout, and one boleto or Pix charge for each
  installment of an invoice, issued when the invoice is posted.
- Notifications by webhook, checked by the signature PagBank sends.
- Refund (full or partial), manual capture and void.

The number of installments, the interest and the amount charged come from
`payment_installment`, and the card data (brand, NSU, authorization code) are
recorded on the transaction and on the payment.
