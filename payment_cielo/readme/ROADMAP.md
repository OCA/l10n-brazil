- Cielo gives no signature to validate the notification: a forged one can only
  make Odoo query a payment.
- 3DS needs a Cielo sandbox account and a browser to be exercised end to end:
  the automated tests cover the server side only.
- The Pix QR code issued for an installment of an invoice lives 24 hours at most
  (Cielo limit); the boleto is the right charge for long terms.
- A boleto is not canceled at Cielo when the invoice is reset to draft.
- A Banco do Brasil boleto comes without the digitable line and the module works
  it out from the barcode.
- Debit cards, recurrence, the anti-fraud of Cielo, Zero Auth (a payment of BRL
  1.00 is authorized and voided instead) and the Pix refund by transfer account
  rules are not implemented.
- The card details transit through the Odoo server, which puts the merchant in
  the scope of the PCI-DSS SAQ D questionnaire. Cielo Checkout or the Silent
  Order Post would avoid it.
