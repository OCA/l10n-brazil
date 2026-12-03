Connects the Mercado Pago provider of Odoo to *Payment Installments*.

The provider of Odoo sends every payment to the Mercado Pago checkout in a
single installment. With this module, the installment selector of the payment
form is shown for Mercado Pago, the checkout opens with the number of
installments the payer picked, and the transaction records what Mercado Pago
actually charged: the installments, the total paid with the interest of the
installments, the authorization code and the card brand.

3D Secure, Pix and boleto are handled by the Mercado Pago checkout itself.
