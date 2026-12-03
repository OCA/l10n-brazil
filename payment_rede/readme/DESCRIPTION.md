Payment provider for [Rede](https://www.userede.com.br) (e.Rede API, Itau).

- Credit card payments in installments, with the card typed in the Odoo payment form.
- 3D Secure 2.0 with the MPI of Rede, with the redirect to the challenge of the issuer.
- Pix at the checkout, with the QR code and the copy and paste code on the payment
  status page.
- Capture of an authorization, cancellation and refund (full or partial).
- Cron job that asks Rede about the payments still waiting for an answer.

The number of installments comes from `payment_installment`; the card data and the
Pix instructions come from `l10n_br_payment_gateway`.
