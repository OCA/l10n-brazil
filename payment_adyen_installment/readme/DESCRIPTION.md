Connects the Adyen provider of Odoo to *Payment Installments*, for card
payments in Brazil, where Adyen accepts installments.

The installment selector of the payment form is shown for Adyen, the payment
request sends the number of installments the payer picked, and the transaction
records the authorization code and the card brand.

Adyen charges the amount of the transaction: interest the customer would pay to
the issuer has to be added to that amount by the merchant. To keep the amount
of the transaction and the amount charged equal, only the options without
interest for the payer are offered through Adyen: interest-free options,
options whose interest the company bears, and the interest charged by the
company on a sales order or an invoice, which is already part of the amount.

3D Secure, Pix and boleto are handled by the Adyen provider of Odoo.
