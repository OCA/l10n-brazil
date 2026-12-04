O módulo instala sozinho quando `l10n_br_purchase` e
`l10n_br_fiscal_dfe` estão instalados. Quem gera o pedido precisa do
grupo de compras.

Abra um documento autorizado, com o XML completo, e use **Purchase
Order**. A prévia não grava nada. Se o documento fiscal já foi
importado, as linhas e o produto mapeado vêm dele. Sem documento
importado, as linhas vêm do XML. Uma linha sem produto correspondente
fica na prévia para o usuário escolher o produto antes de confirmar.
Confirmar cria um pedido de compra em rascunho, com o preço e a
descrição da linha, e abre esse pedido. A utilização do documento passa
a **Linked**.

Um segundo clique reabre o mesmo pedido. Cancelar o pedido devolve a
utilização para **Available**.

O botão não gera pedido quando a origem cancelou ou denegou o
documento, quando uma fatura de fornecedor já está lançada, ou quando
a manifestação da NF-e é desconhecimento ou operação não realizada.
