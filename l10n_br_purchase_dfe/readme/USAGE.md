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
quantidade e **DF-es** abre a lista. Quando mais de uma nota ainda
não tem fatura, **Import DF-e** fica ao lado. Se o pedido já tem
nota vinculada, o botão importa só as notas vinculadas que ainda
não têm fatura. Sem vínculo, cria uma fatura em rascunho para cada
nota elegível. **PDF** abre o DANFE ou o DANFSE em outra
aba. O mesmo pedido pode receber várias notas do
fornecedor. Cada **Link DF-e**, **Fill from DF-e** e **Import DF-e**
acrescenta a nota e não solta as anteriores. Quando só uma nota está
vinculada e ainda não tem fatura, **Unlink DF-e** solta essa nota e
mantém as linhas. No rascunho, **Fill from DF-e** também fica na
faixa: o botão é o principal enquanto a nota ainda não preencheu
linha e fica cinza depois, como o unlink. Com várias notas, o unlink
fica na lista, na linha já ligada. As notas vinculadas aparecem no
pedido pelo tipo e o número; com uma só, a chave também aparece, sem
abrir o formulário da caixa.

**Link DF-e** só grava a nota no pedido. As linhas permanecem como o
comprador lançou, e a fatura não é criada. O `xPed` não é exigido
nesse clique. **Fill from DF-e** abre a prévia e, na confirmação,
grava quantidade, preço e impostos nas linhas daquela nota, sem
criar fatura. Se o rascunho já tiver linhas, a prévia avisa. A linha
casa sozinha quando o `xPed` e o `nItemPed` citam o pedido, ou quando
o produto é único nos dois lados. Quando a nota tem um único
item e as linhas ainda livres do mesmo tipo cobrem a nota, a
prévia mantém essas linhas, com a quantidade do pedido e o preço
unitário que preserva o total de cada linha. No serviço basta o
valor somar; na mercadoria a quantidade também precisa somar.
Várias linhas de mercadoria seguem a mesma regra, agrupadas pelo
produto, quando cada linha do pedido cabe em uma linha da nota.
Se o produto se repetir, ou a NFS-e trouxer
o produto padrão da empresa contra linhas de serviço distintas, o
comprador escolhe a linha do pedido na prévia. A confirmação atualiza
só as linhas casadas e mantém o produto, a distribuição analítica e
o desconto. As outras linhas do rascunho ficam. Linha da prévia sem
par entra como linha nova. Cada linha gerada ou preenchida pela DF-e
guarda o pedido, o item daquela nota e a nota de origem. Se o XML já
trouxe `xPed` e `nItemPed`, esses valores permanecem.

O botão **DF-e**, ao lado das faturas, abre a lista completa.
Bloqueadas aparecem com o motivo e sem o botão de importar. Abrir a
lista não grava nada. Cada linha mostra a série e tem **PDF**, que
gera o DANFE ou o DANFSE a partir do XML completo, **Link DF-e**,
**Fill from DF-e** no rascunho e **Import DF-e** no pedido confirmado.
A coluna **Filled** marca a nota que já gravou linha neste pedido.
O vínculo sozinho não marca essa coluna. As outras notas do mesmo
fornecedor continuam na lista e podem ser importadas no mesmo pedido.
O PDF segue disponível. Se o valor da
nota diferir do total do pedido, a coluna **Reason** avisa, sem
bloquear o vínculo nem a importação. Quando o produto da nota é
único e o subtotal dessas linhas fecha com a nota, o aviso não
aparece. Depois de **Import DF-e**, o pedido informa a fatura em
rascunho.
Pedido cancelado ou já faturado esconde a faixa e o botão. Em rascunho
ou enviado a faixa continua visível, sem o botão de importar.

A fatura nasce do XML, ou reaproveita o rascunho já importado, e liga
a linha do pedido quando o alvo é único: `xPed` e `nItemPed`, a marca
gravada na linha gerada pela DF-e, ou uma única linha dos dois lados.
Nesse caso a fatura usa o produto da linha do pedido, inclusive quando
a NFS-e já tinha recebido o produto padrão da empresa. O preço e a
descrição do XML permanecem. Duas linhas no pedido, sem essa marca,
não escolhem o produto. Valor parecido não casa. A linha preenchida
por uma nota fica reservada para essa nota; outra nota do mesmo
produto não a toma. Linha da fatura sem par fica sem vínculo, e o
pedido avisa essas linhas, com o texto inteiro e sem edição. As
linhas do pedido que outra nota ainda vai cobrir não entram nesse
aviso.

Quando a nota tem um único item e o pedido tem várias linhas do mesmo
tipo que cobrem essa nota, a fatura ganha uma linha para cada linha
do pedido. No serviço, as linhas entram quando os valores somam o
valor da nota. Na mercadoria, entram quando a quantidade e o valor
também somam os da nota. Várias linhas de mercadoria seguem a mesma
regra, agrupadas pelo produto: a fatura segue as linhas do pedido
quando a quantidade e o valor de cada produto fecham e cada linha do
pedido cabe em uma linha da nota. Cada linha usa o produto e a
quantidade do pedido, e o preço unitário preserva o total da linha. A
linha fica ligada ao pedido e lança na conta de despesa do produto.
Os impostos da nota são rateados na mesma proporção. Se a fatura em
rascunho já tiver essas linhas, a importação as mantém e grava o
rateio nelas. Se a soma não fecha, a fatura continua com as linhas
do XML. No rascunho, o preenchimento também mantém essas linhas do
pedido, em vez de acrescentar as linhas da nota.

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
**Purchase Order** e cria um pedido novo. Pedido cancelado fica de
fora. Pedido já vinculado a outra nota do mesmo fornecedor continua
elegível.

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
