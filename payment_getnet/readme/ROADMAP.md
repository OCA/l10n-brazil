The documentation of Getnet is weak (the old portal is gone and the new swagger
is empty), so this module follows the public sources below. **Everything marked
not validated was never called in the sandbox**; run the checks in the
Getnet homologation before the production.

Sources of the fields:

- Official Getnet module for Magento (`Getnet-Brasil/payment-magento`): hosts,
  `/auth/oauth/v2/token`, `/v1/tokens/card`, the Pix answer (`payment_id`,
  `additional_data.qr_code`, `transaction_id`, `expiration_date_qrcode`), the
  boleto answer (`typeful_line`, `bar_code`, `_links` with `boleto_pdf`), the
  notification (`seller_id`, `payment_id` or `id`, `order_id`, `status`, `amount`)
  and its statuses.
- Public SDKs `ramon/getnet-py` (with the recorded sandbox answers of the credit,
  the installments, the denial, the boleto and the cancel) and
  `rjsandim/GetnetSDK` (confirm, cancel and the status table).
- 3DS Getnet - Manual de Integracao v1.6: `getnet_3ds.js`, the
  `gn3ds_*` fields, the ECI values and the names `eci`, `ucaf`, `xid`, `tdsver`,
  `tdsdsxid`.

Not validated in the sandbox:

- The field names of the 3DS result inside the credit request (`credit.authentication`
  here) and the link of the 3DS challenge (a `_links` item whose `rel` has `3ds`).
  The 3DS back-end service of the manual (SOAP, `AuthenticationService`) is the
  merchant service: this module does not implement it.
- The consultation of a payment (`GET /v1/payments/{payment_id}`), used by
  *Confirm Notifications* and by the cron.
- `delayed` for the manual capture and `/confirm` without body.
- Whether the issuer adds its own interest on `INSTALL_WITH_INTEREST` when the
  amount sent already has the interest of the plan (the module sends the amount
  the payer sees).
- `product_type` `service` of the order, `document_number` of the boleto (digits of
  the reference) and the Pix validity of an invoice installment (until its due
  date).

Not done:

- Penalty, interest and discount of the boleto (the fields of Getnet were not
  confirmed), partial refund, refund of Pix and boleto.
- Saved cards (the Getnet vault, `/v1/cards`).
- The newer `/v2/payments` API of the official module.
- A signature for the notification: Getnet does not document one.
