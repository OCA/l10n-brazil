Este módulo é uma base técnica. O uso funcional acontece nos módulos
específicos de cada documento fiscal:

- **NF-e**: instale `l10n_br_nfe_dfe` e acesse
  **Faturamento > Consultas DF-e > NF-e de Terceiros**.

O menu **Faturamento > Consultas DF-e** também dá acesso às visões
genéricas (todos os documentos, registros DF-e brutos e logs de
distribuição) para depuração.

O botão **Importar** só segue quando o documento está autorizado e ainda
sem fatura de fornecedor. Cancelado ou denegado na origem, já lançado ou
já vinculado a uma fatura fica bloqueado, e o motivo aparece no documento.

O formulário do documento exibe o histórico da captura, atualizações de
metadados, recebimento de XML completo, resumo e eventos, importação e
cancelamento oficial no chatter. O XML e os eventos recebidos continuam
anexados aos registros DF-e correspondentes.

A pesquisa da caixa filtra a utilização: **Available** (disponível) e
**Posted** (escriturado). Com compras instalado, **Linked** (vinculado)
entra entre os dois.
