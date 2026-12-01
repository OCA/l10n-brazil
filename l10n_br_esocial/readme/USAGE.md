## Configuração

1. **Certificado**: abra *Configurações > Empresas*, aba eSocial, e informe o
   PFX A1 (o mesmo e-CNPJ dos documentos fiscais) e a senha. É com ele que o
   evento é assinado e que o mTLS é aberto; fica restrito ao grupo de sistema.
2. **Ambiente**: comece em *Produção restrita*. O mesmo evento precisa ser aceito
   lá antes de ir para produção.
3. **Inscrição**: CNPJ para a empresa em geral, CPF para o empregador doméstico.

## Ordem de declaração: as tabelas primeiro

O eSocial recusa um evento que referencia uma rubrica ou uma lotação inexistente,
então declare, em *eSocial > Configuração > Tabelas*:

- **S-1000** — o empregador. O `nrInsc` é a **raiz** do CNPJ (8 posições), não o
  CNPJ completo; o módulo preenche assim a partir da empresa, e só usa as 14
  posições nas naturezas jurídicas que o leiaute excetua;
- **S-1005** — cada estabelecimento (matriz, filial, obra);
- **S-1010** — as rubricas, com a natureza (tabela 3) e as incidências;
- **S-1020** — as lotações tributárias;
- **S-1070** — os processos administrativos ou judiciais, quando houver.

Cada tabela tem `iniValid`/`fimValid`: uma alteração é uma linha nova com data,
nunca a edição da linha que já foi declarada.

## Declarar um evento

1. Escolha o evento no menu do domínio (*Trabalhadores e vínculos*, *Folha e
   remuneração*, ...).
2. Preencha — escolhendo o funcionário, o contrato ou a empresa, o módulo
   preenche o que já sabe (CPF, nome, nascimento, admissão, cargo, CBO,
   estabelecimento) **só nos campos vazios**.
3. Salve em rascunho o quanto quiser: o payload é editável enquanto não assinado.
4. **Gerar XML assinado**: valida contra o XSD oficial, assina e congela o
   payload. Daqui em diante, qualquer edição é recusada — o lote transmite o XML
   guardado.
5. Baixe o XML se quiser arquivar, ou leve o evento direto ao lote.

## Transmitir

Em *eSocial > Transmissão e retorno > Lotes*: crie um lote, adicione os eventos
assinados da empresa e transmita. Um lote carrega eventos de um **único grupo**
(1 tabelas, 2 não periódicos, 3 periódicos) — o eSocial recusa a mistura, e o
módulo recusa antes de você perder a viagem. O retorno é guardado no lote e cada
evento passa a aceito ou rejeitado, com o código da regra.

## Corrigir

- **Retificação**: um evento novo com `indRetif=2` e o recibo do anterior.
- **Exclusão**: S-3000, dentro do prazo, referenciando o recibo.
- **Folha já fechada**: reabra o movimento com **S-1298**, corrija e feche de novo
  com **S-1299**. Sem a reabertura o eSocial recusa a retificação de um período
  encerrado — e é por isso que o S-1298 está aqui.

## Quando a folha (ou o SST) é de terceiro

O empregador é sempre o declarante, mas quem opera pode ser a contabilidade, um
BPO de folha ou um fornecedor de SST. Em *Configuração > Quem declara*, registre
cada família com o terceiro, o perfil da procuração e a data a partir da qual ele
declara. A partir daí o lote **recusa** transmitir aquela família, que é o
acidente mais comum: dois sistemas enviando a mesma chave de evento, o segundo
rejeitado como duplicado.

O perfil da procuração importa: só o perfil **Especial** permite reabrir (S-1298)
e fechar (S-1299) o movimento; o perfil SST cobre apenas os eventos de saúde e
segurança.

## Auditoria: o que o outro declarou

*Transmissão e retorno > Importar XML* recebe o XML que o escritório transmitiu
(ou o retorno com os recibos) e grava o evento com a situação e o recibo
originais. Serve para conferir o que foi declarado em nome da empresa antes de
fechar o mês, e como memória do que existiu quando o contrato com o escritório
terminar.

## Limites que você deve conhecer

- o módulo valida o **leiaute** (XSD) e assina; as regras de negócio (R-xxxx) só
  voltam do eSocial. Um evento bem formado pode ser rejeitado por uma regra;
- não há folha de pagamento aqui: os eventos S-1200/S-1210 podem ser preenchidos
  à mão, importados, ou por um módulo de folha — a integração com os módulos de
  folha da OCA será feita num `l10n_br_esocial_payroll`;
- famílias de **SST** (S-2210/2220/2221/2240), **TSVE** (S-2300) e **processos
  trabalhistas** vêm em módulos próprios, instalados só por quem precisa;
- os prazos ficam no Manual de Orientação do eSocial e mudam por nota
  orientadora: confira antes de fechar a competência.
