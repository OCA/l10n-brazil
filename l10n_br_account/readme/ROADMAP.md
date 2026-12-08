
## Ajustes diretos de impostos na origem

Os valores calculados de bases e impostos são recalculados na fatura, mesmo
que tenham sido editados diretamente na linha do pedido. O par quantidade e
preço tributáveis é preservado, mas os ajustes dos campos calculados de
impostos não são transportados como valores definitivos.

Por exemplo, nos dados de demonstração, uma linha de 2 unidades comerciais a
R$ 500, com quantidade tributável 20 e preço tributável R$ 50, calcula base de
ICMS R$ 1.032,50 e ICMS R$ 123,90. Se a base e o ICMS forem alterados no pedido
para R$ 900,00 e R$ 162,00, a fatura integral recalculará R$ 1.032,50 e
R$ 123,90, sem alterar os valores editados no pedido. Essa limitação é
intencional: a origem também pode conter valores defasados por mudança de
alíquota ou quantidade. A divergência em uma fatura integral de uma única
origem gera um warning nos logs técnicos, com os valores anteriores e
recalculados; parciais e agrupamentos ficam em debug. Esse registro não
identifica por si só se o valor veio de edição manual ou de uma regra antiga.
