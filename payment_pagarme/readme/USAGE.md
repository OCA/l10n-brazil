**Card and installments.** The payer picks the number of installments on the
payment form. The amount sent to Pagar.me is the amount charged: when the payer
pays interest, it goes as a second item of the order and the card is charged in
the chosen number of installments. When the company bears the interest, only
the amount is charged. Pagar.me answers NSU, authorization and brand, recorded
on the transaction and on the payment.

**3D Secure.** With 3DS on, the browser authenticates the card with the Stone
library (frictionless or with a challenge in a window) before the order is
created; the result is sent in the `authentication` of the card payment.

**Pix and boleto.** At the checkout the order is issued when the payer confirms
and the status page shows the Pix code or the boleto line until it is paid. On
invoices, one charge is issued per open installment; paying one installment
settles only that installment.

**Refund, capture, void.** Use the buttons of the transaction. With *Capture
manually* on the provider, the card is only authorized until it is captured.
