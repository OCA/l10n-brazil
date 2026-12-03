Common ground of the Brazilian payment gateway modules of this repository
(PagBank, Cielo, Rede, Pagar.me, Getnet, Asaas):

- the payer as the gateways ask for it: name, e-mail, CPF or CNPJ, phone split
  into area code and number, and the address with street number and district;
- a log filter that drops or masks card data, documents and contact data;
- the card fields of the inline payment form, with the brand read from the
  number, that each provider tokenizes or encrypts in the browser when its
  gateway allows;
- Pix and boleto charges issued by a gateway recorded on the transaction with
  the fields of *Brazilian Payments: Boleto and Pix* (`l10n_br_payment`), so the
  payer sees how to pay on the payment status page, on the order and on the
  invoice portal.
