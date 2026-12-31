1. At the Melhor Envio panel (sandbox or production), create an application under
   *Integrações > Área Dev.* with the redirect URL
   `https://<your odoo>/melhorenvio/oauth/callback`.
2. In *Inventory > Configuration > Delivery > Melhor Envio Accounts* (administrators
   only), create an account with the environment, the technical contact e-mail, the
   Client ID and the Secret, then click *Authorize at Melhor Envio*. A token generated
   at the Melhor Envio panel can be pasted in *Access Token* instead.
3. Click *Synchronize Services*: one delivery method is created per service. Archive
   the services you do not offer and set the box dimensions on the ones you keep.

The delivery methods use the delivery product of the account. The default one has no
company and is shared by all the accounts, so the delivery methods have no company
either; an account only quotes and buys labels for the orders of its own company. To
keep the delivery methods of an account in its company, set a delivery product of that
company on the account before synchronizing.

The services are created with the integration level *Get Rate*: validating the
delivery buys nothing, the label is bought with the button of the delivery.

To have the carrier in the transport group of the NF-e, set the partner of the carrier
(Correios, Jadlog and so on) on the delivery method, as in any delivery method of
`l10n_br_delivery`.

The quotation uses the weight of the products of the order (at least 50 g) and the
ZIP code of the warehouse address as origin. Weights go to Melhor Envio in kilograms
and amounts in reais, converted from the units of the database. The label needs the
street, the city, the ZIP code and the CPF or CNPJ of the warehouse and of the
customer.
