Nothing changes for the payer: on the order portal or at the eCommerce
checkout, they pick the number of installments and pay. Below, 12 drawers at
R$ 100.00 with IPI of 3.25% make a quotation of R$ 1,239.00; 12x with 10% of
interest charged by the company shows a total of R$ 1,362.90.

![Installment selector on a Brazilian order](../static/description/selector.png)

When the payment is confirmed, the interest goes to the other costs of the
goods, the quotation is confirmed and its total becomes what was paid:

![Order history after the payment](../static/description/order_history.png)

On the order, look at the totals: *Other Costs* holds R$ 120.00, the IPI is
computed on it too, and *Total* is the R$ 1,362.90 the payer was shown. The
lines keep their unit price and no surcharge line is added. The other costs
follow the order to the invoice and to the NF-e (vOutro).

![Totals of the order](../static/description/order_totals.png)
