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
documento, a faixa traz tipo, série, número, data, valor, **PDF**,
**Link DF-e** e, no rascunho, **Fill from DF-e**. **Import DF-e**
aparece depois de confirmar o pedido. Com vários, a faixa informa a
quantidade e **Choose DF-e** abre a lista.

**Link DF-e** só grava a nota no pedido. As linhas permanecem como o
comprador lançou, e a fatura não é criada. O `xPed` não é exigido
nesse clique. **Fill from DF-e** abre a prévia e, na confirmação,
grava fornecedor, linhas, quantidade, preço e impostos no rascunho,
sem criar fatura. Se o rascunho já tiver linhas, a prévia avisa que a
confirmação as substitui. Quando a nota tem um único serviço e as
linhas de serviço do rascunho somam o valor da nota, a prévia mantém
essas linhas, com a quantidade do pedido e o preço unitário que
preserva o total de cada linha. Cada linha gerada ou preenchida pela DF-e
guarda o pedido e o item da nota. Se o XML já trouxe `xPed` e
`nItemPed`, esses valores permanecem.

O botão **DF-e**, ao lado das faturas, abre a lista completa.
Bloqueadas aparecem com o motivo e sem o botão de importar. Abrir a
lista não grava nada. Cada linha mostra a série e tem **PDF**, que
gera o DANFE ou o DANFSE a partir do XML completo, **Link DF-e**,
**Fill from DF-e** no rascunho e **Import DF-e** no pedido confirmado.
Quando o pedido já está vinculado a uma nota, **Import DF-e** fica só
nessa nota. As outras do mesmo fornecedor continuam na lista, com o
motivo, e o PDF segue disponível.
Pedido cancelado ou já faturado esconde a faixa e o botão. Em rascunho
ou enviado a faixa continua visível, sem o botão de importar.

A fatura nasce do XML, ou reaproveita o rascunho já importado, e liga
a linha do pedido quando o alvo é único: `xPed` e `nItemPed`, a marca
gravada na linha gerada pela DF-e, ou uma única linha dos dois lados.
Nesse caso a fatura usa o produto da linha do pedido, inclusive quando
a NFS-e já tinha recebido o produto padrão da empresa. O preço e a
descrição do XML permanecem. Duas linhas no pedido, sem essa marca,
não escolhem o produto. Valor parecido não casa. Linha sem par fica
sem vínculo, e o pedido avisa as linhas que sobraram.

Quando a nota tem um único serviço e o pedido tem várias linhas de
serviço cujos valores somam o valor da nota, a fatura ganha uma linha
para cada linha do pedido. Cada linha usa o produto e a quantidade do
pedido, e o preço unitário preserva o total da linha. A linha fica
ligada ao pedido e lança na conta de despesa do produto. Os impostos da nota são rateados na mesma proporção. Se a
soma não fecha, a fatura continua com a linha única do XML. Mercadoria
não é rateada dessa forma.

Um segundo clique reabre o mesmo pedido. Cancelar o pedido devolve a
utilização para **Available**.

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
