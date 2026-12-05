Nothing changes in the day-to-day: the due date computed on the invoice already lands on
a banking business day.

The shift is applied to the due date of each instalment, after the standard computation
of that date, so modules that rewrite the payment term computation and still ask each
line for its due date (`account_payment_term_extension`) keep the shift, and a term left
as *No shift* behaves exactly as before.
