A configuração fica na operação fiscal de origem, aba **Operações
Subsequentes**: cada linha diz qual operação será gerada, em que situação, com
qual tipo de documento (vazio mantém o da origem), para qual parceiro (vazio
mantém o da origem) e se o documento gerado referencia o de origem.

Todo documento de uma operação com essa configuração ganha as linhas
subsequentes, listadas no próprio documento. Quando a situação configurada é
atingida, o documento subsequente é criado a partir da origem e confirmado:

- uma situação do documento (por exemplo, "A Enviar" ou "Autorizada"): gera
  quando o documento de origem chega a essa situação;
- **Gerar Nota Fiscal de Remessa**: gera na primeira mudança de situação do
  documento de origem;
- **Gerar Nota Fiscal de Cupons Fiscais**: gera na primeira mudança de situação
  quando a origem é um cupom (NFC-e, CF-e ou cupom de ECF);
- **Manualmente**: não gera pela tela; a geração só acontece quando chamada com
  `manual` no contexto.

Quando a origem já está autorizada, um erro na geração não desfaz a autorização:
a mensagem do erro vai para o histórico do documento de origem e a linha
subsequente continua pendente.
