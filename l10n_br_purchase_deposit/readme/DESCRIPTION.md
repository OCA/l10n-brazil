Integrates the vendor deposits of `purchase_deposit` with the Brazilian
localization.

The deposit is billed without fiscal document: the deposit line of the
purchase order has no fiscal operation and no taxes, and the deposit bill
books the amount on the deposit account against the vendor payable.

The final bill carries the fiscal document of the vendor with the full value
of the goods. The deposit is deducted by a line that is not part of the
fiscal document: it lowers the accounting entry, the bill total and the
payment terms only.

A final bill never deducts more than its own amount to pay. When the goods
arrive in parts, what is left of the deposit is deducted from the next bills
of the order, so no bill turns into a refund.
