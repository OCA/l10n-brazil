1. Go to *Accounting > Configuration > Payment Providers* and open **Rede**.
2. Fill in the **PV (Affiliation)** and the **Integration Key**, both from the Use Rede
   portal (*Para vender > e-commerce > Chave de integracao*). They are the client id and
   the client secret of the OAuth 2.0 authentication of Rede. The sandbox credentials
   come from the Rede developer portal, project of type e.Rede.
3. Set the state to *Test mode* for the sandbox of Rede or to *Enabled* for production.
4. **3D Secure**: leave it *Off*, or choose *On, go on without it when it fails* or *On,
   decline when it fails*. The service must be hired on the Use Rede portal.
5. **Reference Prefix**: letters and digits put before the transaction number in the
   order code sent to Rede (16 characters at most). Use a different prefix for each
   database that shares the same PV.
6. Create an installment plan for the provider (*Card Installment Plans*), with up
   to 12 installments. Rede does not calculate interest: the interest of an option is
   added to the amount charged when the customer pays it.
7. For Pix, ask Rede (call center 4001 4433 or 0800 728 4433) to register the webhook
   address shown in the **Webhook URL** field, with your CNPJ and PV, and enable your
   Itau Pix key on the Use Rede portal. If you set a **Webhook Token**, tell Rede to send
   it in the `Authorization` header. Without the webhook, the cron job *Rede: update
   pending transactions* finds the paid Pix every 15 minutes.
8. Manual capture: turn on *Capture Amount Manually* in the provider to only authorize
   the card; capture or void from the transaction.
