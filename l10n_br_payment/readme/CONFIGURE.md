To enable the automatic creation of a payment transaction upon invoice validation:

- On the payment mode associated with the automatic creation, enable the field **Generate boletos on invoice**.
- Select the **Payment Provider** that will be used to issue the payments.

To settle a boleto paid with a different amount, set on the same payment mode:

- **Interest Received Account**: the excess of a boleto paid after the due date, up to the penalty and monthly interest of the mode, is posted here as income. Without it the excess stays open on the invoice.
- **Discount Granted Account**: a boleto paid with less, within the early payment discount of the payment term, posts the difference here as a granted discount. Empty uses the cash discount account of the company.

Any other difference (less without discount, more than the charges allow) is not adjusted and stays open on the invoice.

For the bank to protest an unpaid boleto, or to report its payer to a credit bureau, set **Protest After (Days)** or **Negativation After (Days)** on the payment mode (one of the two; 0 for neither). The days go with the registration of the boleto, when the payment provider supports it.
