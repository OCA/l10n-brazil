O módulo instala sozinho quando `l10n_br_purchase` e
`l10n_br_fiscal_dfe` estão instalados. Quem gera o pedido precisa do
grupo de compras.

Abra um documento autorizado, com o XML completo, e use **Import** ou
**Purchase Order**. Os dois abrem o assistente de importação do XML.
Além de **Import Fiscal Document** e **Import Account Move**, o
assistente tem **Import Purchase Order**.

Mapeie o produto nessa tela (grade da NF-e ou produto de serviço da
NFS-e). **Import Purchase Order** cria o pedido de compra em rascunho,
a fatura de fornecedor em rascunho e o documento fiscal, com o produto
mapeado. A utilização do documento na caixa passa a **Linked**.

Se a fatura já existir em rascunho, o botão não cria outra: o pedido
sai das linhas dessa fatura, inclusive o produto. Uma fatura já
lançada não gera pedido.

No pedido de compra ainda sem fatura, a página **DF-e** lista as NF-e
e NFS-e daquele fornecedor. Bloqueadas aparecem com o motivo e sem
botão. Havendo um único documento elegível, ele fica destacado. Abrir
a lista não grava nada.

**Import Vendor Bill** exige o pedido confirmado. A fatura nasce do
XML, ou reaproveita o rascunho já importado, e liga a linha do pedido
quando o alvo é único: `xPed` e `nItemPed`, ou um único produto dos
dois lados. Valor parecido não casa. Linha sem par fica sem vínculo, e
o pedido avisa as linhas que sobraram.

Um segundo clique reabre o mesmo pedido. Cancelar o pedido devolve a
utilização para **Available**.

O botão não gera pedido quando a origem cancelou ou denegou o
documento, quando uma fatura de fornecedor já está lançada, ou quando
a manifestação da NF-e é desconhecimento ou operação não realizada.
