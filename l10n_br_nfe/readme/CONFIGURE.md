As opções de impressão da DANFE ficam em perfis, em *Fiscal > Configuração >
Outros > Perfis de DANFE*: margens, posição do canhoto, canhoto de coleta da
transportadora, fonte, casas decimais, dados exibidos na descrição do produto
e carimbo de rodapé, entre outras. Cada empresa usa o perfil escolhido no campo
*Perfil de DANFE*, na aba *Fiscal > NF-e* do cadastro da empresa.

A etiqueta (DANFE Simplificado - Etiqueta) também usa o perfil de DANFE,
seção *Simplified DANFE - Label*:

- o tamanho do papel, 100 x 150 mm por padrão (a NT 2020.004 exige pelo
  menos 55 mm de largura), e as margens;
- imprimir ou não o total da NF-e (opcional desde a NT 2020.004 v1.10),
  o endereço de entrega e a lista de itens.

A fonte é a mesma do perfil.

Na importação de uma NF-e de entrada, o PIS e a COFINS da linha vêm, por
padrão, das alíquotas declaradas pelo fornecedor. Quando nenhum imposto fiscal
tem a alíquota declarada, o valor do PIS ou da COFINS não é importado (ficam o
CST, a base e a alíquota) e o documento fiscal recebe uma mensagem com os
valores declarados, para o lançamento manual do imposto.

Uma empresa do regime não cumulativo (lucro real) credita pelas próprias
alíquotas (1,65% e 7,6%), qualquer que seja o regime do fornecedor. Para isso,
marque *Map PIS/COFINS on Incoming NF-e Import* na aba *Fiscal > NF-e* do
cadastro da empresa. Nas compras (operação fiscal do tipo *Purchase*), o PIS e
a COFINS da linha tributada pelo fornecedor (CST 01 ou 02, com base) passam a
vir do mapeamento fiscal (PIS/COFINS da empresa, NCM e linha da operação
fiscal), quando ele dá um imposto percentual com crédito (CST de entrada 50 a
56): o valor é a base do XML vezes a alíquota mapeada. O PIS e a COFINS são
remapeados juntos: se um dos dois não puder ser mapeado (por exemplo, um deles
monofásico, isento ou sem base), os dois ficam como vieram no arquivo e a linha
é informada no documento fiscal. As outras linhas (CST 49/99, devoluções e
outras entradas) também ficam como vieram.

Essas regras valem para a importação pelo assistente de importação de
documentos fiscais (inclusive o envio de XML pela fatura de fornecedor). Outras
rotas que chamam a importação do XML diretamente não as aplicam.
