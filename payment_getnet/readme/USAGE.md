**Card.** The payer fills the card and picks the installments. The server
tokenizes the card and asks Getnet to authorize the payment with
`transaction_type` and `number_installments`:

- one installment: `FULL`;
- interest paid by the customer and not taken by the company: `INSTALL_WITH_INTEREST`
  (installments financed by the issuer);
- any other installment payment: `INSTALL_NO_INTEREST` (financed by the store).

The amount sent is what the payer pays (`amount_charged`). On approval the
transaction records the payment id, the NSU (`terminal_nsu`), the authorization
code and the card brand.

**3DS.** With the 3DS script configured, the browser runs the authentication
before the payment, and `eci`, `ucaf`, `xid`, `tdsver` and `tdsdsxid` go with the
request when the authentication succeeded (ECI 01, 02, 05 or 06). When Getnet
answers that the payment waits for a challenge, the transaction stays pending and
the payer goes to the challenge page, served by the server in a sandbox; the
notification or the cron finishes the transaction.

**Pix and boleto.** The payment status page shows the QR code and the copy and
paste code, or the digitable line. The transaction is pending until Getnet
notifies the payment.

**Invoices.** When an invoice is posted with a payment mode of this provider, a
boleto (or Pix charge) is issued for each installment, and the payment of one
reconciles that installment only.

**Refund, capture, void.** The card payment can be refunded in full
(`/cancel`). With *Capture Amount Manually*, the card is authorized with
`delayed` and captured or voided from the transaction.
