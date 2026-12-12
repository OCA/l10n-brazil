Card payments in installments through [Asaas](https://www.asaas.com), with 3D
Secure, for the payment form of Odoo (portal, e-commerce, invoices and orders).

- the payer types the card in the payment form and chooses the installments
  offered by the plans of *Payment Installments*; Asaas creates one charge per
  installment, linked by an installment id;
- 3D Secure: when the issuing bank asks for a challenge the payer is sent to it
  and comes back to the status page; the result arrives by webhook;
- saved cards (Asaas credit card token), refunds (full, partial and of a whole
  installment plan) and manual capture of a pre-authorization;
- webhook authenticated by the token of the account, idempotent.

Boleto and Pix of Asaas are not issued here: they already exist through the
brbank library (adapter `asaas`) in the module `l10n_br_payment_brbank`
(OCA/l10n-brazil#5556), so this module only does the card and does not
duplicate them.
