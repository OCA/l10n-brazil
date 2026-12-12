**Card.** The payer picks the card payment method, fills in the card and, when
the plan offers it, the installments. If 3DS is enabled, the issuer challenge
opens on the payment page when the issuer asks for it. A payment with a
saved card is always made in a single installment.

**Pix.** The payer picks Pix, confirms, and the status page shows the QR code and
the copy and paste code. The transaction stays pending until Cielo notifies the
payment.

**Boleto.** The same, with the digitable line (worked out from the barcode when
Cielo does not return it, as in Banco do Brasil boletos) and the due date.

**Invoices.** Posting an invoice whose payment mode uses the provider issues one
boleto or Pix per installment, each in its own transaction that reconciles only
its installment.

**Refunds.** From the transaction, a full or partial refund is sent to Cielo
(`void` with the amount). A payment authorized and not captured can be captured or
voided from the transaction when the provider is set to manual capture.
