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

No pedido de compra ainda sem fatura, uma faixa abaixo do status
mostra as NF-e e NFS-e elegíveis daquele fornecedor. Com um único
documento, a faixa traz tipo, série, número, data, valor, **PDF** e
**Import DF-e**. **PDF** abre o DANFE ou o DANFSE em outra aba. Com
vários, a faixa informa a quantidade e **Choose DF-e** abre a lista.

O botão **DF-e**, ao lado das faturas, abre a lista completa.
Bloqueadas aparecem com o motivo e sem o botão de importar. Abrir a
lista não grava nada. Cada linha mostra a série e tem **PDF**, que
abre o DANFE ou o DANFSE em outra aba, e **Import DF-e**.
Pedido cancelado ou já faturado esconde a faixa e o botão. Em rascunho
ou enviado a faixa continua visível, sem o botão de importar.
**Import DF-e** aparece depois de confirmar o pedido.

A fatura nasce do XML, ou reaproveita o rascunho já importado, e liga
a linha do pedido quando o alvo é único: `xPed` e `nItemPed`, ou um
único produto dos dois lados. Uma NFS-e sem produto usa o produto e a
unidade dessa única linha do pedido, e mantém o preço do XML. Valor
parecido não casa. Linha sem par fica sem vínculo, e o pedido avisa as
linhas que sobraram.

Um segundo clique reabre o mesmo pedido. Cancelar o pedido devolve a
utilização para **Available**. O filtro **Linked** da caixa lista só
os documentos com pedido ainda em uso.

Quando o XML completo traz um `xPed` de um pedido aberto do mesmo
fornecedor e da mesma empresa, o botão do formulário passa a
**Link Purchase Order**. Ele grava o documento nesse pedido, a
utilização fica **Linked** e o formulário do pedido abre. Nenhum
pedido novo é criado e a fatura não é importada nesse clique. O pedido
pode estar em rascunho; a faixa do pedido continua pedindo a
confirmação antes de **Import DF-e**. Vários pedidos citados
abrem uma lista só deles, e o vínculo só é gravado no pedido escolhido.
Sem `xPed`, ou sem pedido correspondente, o botão continua
**Purchase Order** e cria um pedido novo. Pedido cancelado, ou já
vinculado a outro documento da caixa, fica de fora.

Quando a origem cancela um documento que está só vinculado a um pedido
de compra, o pedido recebe uma atividade e uma nota no chatter. A nota
traz a chave, o fornecedor, o valor, o pedido, a fatura (quando já
existir) e a origem. O pedido não é cancelado e a fatura não muda.
Processar o mesmo cancelamento outra vez não cria um segundo aviso. Uma
fatura de fornecedor já lançada continua sendo tratada pelo alerta da
própria fatura.

O botão **Purchase Order** fica oculto, sem criar pedido, quando a
origem cancelou ou denegou o documento, quando uma fatura de fornecedor
já está lançada, ou quando a manifestação da NF-e é desconhecimento ou
operação não realizada. O motivo aparece na faixa do documento e na
coluna **Purchase Block Reason** da lista do monitor. Sem o XML
completo, o botão continua visível e a tentativa explica que o DF-e
precisa estar completo.
