**Pré-requisito:** `nfelib >= 3.4.0` (primeira versão com os bindings
nf3e/nfag/nfgas/nfcom).

**Importar o documento fiscal:**

1. Abra o assistente de importação em *Fiscal > Documentos Fiscais > Importar
   Documento Fiscal* e selecione o XML (NF3e, NFAg, NFGas ou NFCom).
2. O assistente detecta o tipo de documento pela tag raiz do XML, resolve a
   chave de acesso, o emissor (CNPJ) e sugere a operação fiscal a partir do
   CFOP quando existir (NFAg não tem CFOP: selecione a operação manualmente).
3. Revise o de-para das linhas (produtos casados por código do fornecedor ou
   `default_code`; UoM com fallback "Unidades").
4. Confirme: o `l10n_br_fiscal.document` é criado com `issuer='partner'` e
   `imported_document=True`, preservando os impostos declarados no XML, e o
   XML original fica anexado ao documento.
5. Reimportar o mesmo arquivo é idempotente: o assistente reconhece a chave
   de acesso e reutiliza o documento existente.

**Gerar a fatura (account.move):**

Este módulo depende apenas de `l10n_br_fiscal`. Quando o `l10n_br_account`
também está instalado, o mesmo documento fiscal importado pode ser contabilizado
sem nenhuma alteração de código:

- pelo assistente, com o botão *Importar e abrir Fatura*
  (`action_import_and_open_move`), que chama
  `account.move.import_fiscal_document(edoc)`;
- ou a partir do documento fiscal importado, reaproveitando o fluxo genérico
  existente de importação de documentos do `l10n_br_account`.

Os campos fiscais extras (classe de consumo, tipo de ligação, grupo de tensão,
faturamento/gFat...) ficam na aba *Utility Document* do formulário do documento
fiscal e são consumidos pelo `l10n_br_sped_efd_icms_ipi` (C500 e afins).
