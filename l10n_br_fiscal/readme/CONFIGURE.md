Para uma boa configuração fiscal, você tem que revisar bem:

- em Configurações: as operaçoes fiscais que você vai usar, as linhas de
  operação fiscal e as definições das taxas nessas linhas.
- a configuração fiscal da sua empresa (aba fiscal)
- a configuração fiscal dos clientes e fornecedores (aba fiscal) e dos
  produtos (aba fiscal).

## Extinção do PIS/COFINS (reforma tributária)

A partir de 01/03/2027 o PIS/COFINS é substituído pela CBS. Para impedir
documentos com PIS/COFINS nessa data ou depois, marque **Bloquear PIS/COFINS
após a extinção pela reforma tributária** em Configurações > Fiscal > Geral
(desativado por padrão).

Com a opção marcada, são bloqueados: o lançamento de faturas, notas de crédito
e recibos (de cliente e de fornecedor) e, quando os módulos estão instalados, a
confirmação de pedidos de venda e de compra e a geração de faturas recorrentes
de contratos.

A data de corte vem inteiramente do parâmetro de sistema
`l10n_br_fiscal.pis_cofins_sunset_date` (Configurações > Técnico > Parâmetros
do Sistema, formato `YYYY-MM-DD`), instalado com o valor padrão 01/03/2027
(cronograma atual da LC 214/2025); não há nenhuma data fixa no código. Ajuste
esse parâmetro caso a Receita Federal ou o STF alterem o cronograma.
