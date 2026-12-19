**Card.** The payer types the card and picks the installments. The card goes in the
body of the request to Rede, the moment the payer confirms, and is neither stored nor
logged. Rede does not tell whether the interest belongs to the merchant or to the
issuer: it charges the amount sent. That amount is the value the payer pays, so when the
interest of the option is paid by the customer the amount sent already includes it, and
when the company bears it the amount is the one of the transaction. The NSU, the
authorization code, the card brand and the number of installments Rede answers are
recorded on the transaction.

**3D Secure.** When the service is on, the request carries the device data of the
browser and the return addresses. If the issuer asks for a challenge, Rede answers with
the address of the authentication page and the payer is sent there; on the way back
(or when Rede notifies the callback) Odoo asks Rede for the result of the order. A payer
that never comes back has the payment canceled by the cron job after one hour.

**Pix.** Choosing Pix creates a dynamic QR code at Rede. The status page shows the QR
code and the copy and paste code, and the transaction stays pending until Rede notifies
the payment (or the cron job finds it).

**After the payment.** Authorizations can be captured (whole amount) or voided from the
transaction. Refunds are made from the transaction, full or partial; a full refund gives
back what the payer paid, interest included. Rede confirms most card cancellations on the
next day, so such a refund stays pending until then.
