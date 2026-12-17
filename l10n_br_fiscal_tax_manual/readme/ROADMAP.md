- O valor 0 significa "cálculo automático", então não é possível zerar um
  imposto manualmente. Uma evolução possível é um booleano por imposto.
- CBS e IBS já têm override manual de base/valor, igual aos demais impostos.
- Em faturamento ou recebimento parcial de uma linha de pedido, o valor
  manual é copiado integralmente para cada documento parcial (não é
  rateado pela quantidade faturada/recebida).
