O módulo instala sozinho quando `l10n_br_account` e
`l10n_br_fiscal_dfe` estão instalados.

Abra uma fatura de fornecedor em rascunho e informe o fornecedor. A
faixa lista as NF-e e NFS-e daquele fornecedor na mesma empresa. Com
uma nota elegível, ou com o número e a série já preenchidos na fatura,
a faixa traz tipo, série, número, data, valor, **PDF** e **Import
DF-e**. **PDF** abre o DANFE ou o DANFSE em outra aba. Com várias notas
e sem esse casamento, a faixa informa a quantidade e **Choose DF-e**
abre a lista.

O botão **DF-e** abre a lista completa. Cada linha mostra a série e
tem **PDF**, que abre o DANFE ou o DANFSE em outra aba, e **Import
DF-e**. Bloqueadas aparecem com o motivo e sem o botão de importar.
Abrir a lista não grava nada. Fatura já importada ou fora de rascunho
esconde a faixa e o botão.

**Import DF-e** preenche a fatura que está aberta. Não cria outra
fatura. Completar o rascunho usa a importação que aplica o XML numa
fatura já existente. A linha casada permanece e recebe quantidade,
preço, descrição e impostos do XML. A conta, o analítico e o vínculo
com o pedido ficam. Linha da fatura sem par sai. Linha do XML sem par
entra. Sem XML completo, cancelada, denegada ou já usada em outra
fatura, a importação é recusada.
