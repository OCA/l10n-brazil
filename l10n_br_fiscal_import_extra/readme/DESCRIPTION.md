Este módulo importa os documentos fiscais eletrônicos "extras" (utilities e
telecom) que já têm bindings na nfelib, mas que não merecem uma infraestrutura
completa de `spec_driven_model` como NF-e, NFS-e ou CT-e:

- **NF3e** (modelo 66) — Nota Fiscal de Energia Elétrica Eletrônica
- **NFAg** (modelo 75) — Nota Fiscal da Água e Saneamento Eletrônica
- **NFGas** (modelo 76) — Nota Fiscal de Gás Canalizado Eletrônica
- **NFCom** (modelo 62) — Nota Fiscal de Comunicação/Telecom Eletrônica

O objetivo é a escrituração: os XMLs são importados como
`l10n_br_fiscal.document` (com `issuer='partner'` e `imported_document=True`),
com os valores de impostos declarados preservados, de forma a alimentar os
relatórios SPED (em especial o `l10n_br_sped_efd_icms_ipi`, registros C500 e
afins) — e não a emissão desses documentos.

A arquitetura é propositalmente simples de manter e estender:

- um importador em Python puro por tipo de documento em `models/importers/`,
  com despacho pela classe raiz do binding nfelib (sniffing da tag raiz);
  adicionar um novo tipo = um arquivo + uma linha no registry;
- campos extras escritos à mão sobre `l10n_br_fiscal.document` e
  `l10n_br_fiscal.document.line` (classe de consumo, tipo de ligação, grupo de
  tensão, dados de faturamento/gFat, código de classificação do item...) —
  exatamente os campos que o mapa SPED já consome via `getattr`;
- tipos de documento 62 (NFCom) e 76 (NFGas) adicionados (66 e 75 já existem
  no `l10n_br_fiscal`).

O módulo depende apenas de `l10n_br_fiscal` (acoplamento fraco com a parte
contábil, ver USAGE) e requer **nfelib >= 3.4.0**.

Limitações intencionais:

- não reproduz a estrutura completa dos XSDs: se alguma empresa precisar
  *emitir* esses documentos, um futuro módulo spec adicionaria os seus próprios
  campos spec prefixados de forma independente, sem conflito com este módulo;
- a chave de acesso de 44 dígitos é parseada por fatiamento (o
  `detectar_chave_edoc` da erpbrasil rejeita os modelos 62/66/75/76);
- o mapeamento `uMed` -> UoM é um TODO por tipo de documento (os XSDs definem
  códigos numéricos sem a descrição das unidades); a importação usa "Unidades"
  como fallback.
