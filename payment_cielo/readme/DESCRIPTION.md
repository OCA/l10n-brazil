Payment provider for [Cielo](https://www.cielo.com.br/e-commerce/api/), through
the Cielo E-commerce API 3.0. It supports:

- credit card payments in installments, with the interest financed by the
  issuer or by the store, according to the installment plan of
  `payment_installment`;
- 3DS 2.x authentication (MPI v2.1 script), optional or required;
- Pix and boleto, at the checkout and for each installment of an invoice;
- tokenization: the card is saved on the Cielo side and only the card token
  returned by Cielo is stored by Odoo;
- manual capture, void, and full or partial refund;
- the notification (webhook) Cielo posts when a payment changes.

The card details go from the browser to the Odoo server and from there to
Cielo. They never reach the database, and every payload and every response is
redacted before being logged: a log file is not a place where a card number may
be kept, and a security code may not be stored at all.
