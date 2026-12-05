Nothing to configure here: install a gateway module (for instance PagBank or
Cielo). When a gateway issues a Pix or a boleto, the payment status page shows
the Pix QR code and copy-and-paste code, or the boleto digitable line, until the
payment is confirmed.

For developers of gateway modules:

- `res.partner._l10n_br_payment_payer_data()` returns the payer;
- `l10n_br_payment_gateway.utils.redact()` cleans a payload before logging it;
- `payment.transaction._l10n_br_set_pix()` and `_l10n_br_set_boleto()` record
  what the gateway returned;
- the inline form calls the `l10n_br_payment_gateway.card_form` template, and
  the provider script reads it with `readCard()` from
  `@l10n_br_payment_gateway/js/card_form`.
