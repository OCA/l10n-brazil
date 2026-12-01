Declaração dos eventos do **eSocial** (leiaute S-1.3) a partir do Odoo.

Este módulo é a camada de negócio de uma implementação gerada: os modelos
abstratos de cada leiaute vêm do módulo `l10n_br_esocial_spec` (gerado dos XSD
oficiais por `esociallib`, um módulo por evento), e aqui cada evento ganha um
modelo concreto com o `l10n_br_esocial.event.mixin`: situação, XML assinado,
lote, certificado, transmissão e importação.

O que ele faz:

- monta o evento a partir dos campos do próprio leiaute, valida contra o XSD
  oficial e assina com o certificado A1 (e-CNPJ) da empresa;
- guarda o XML assinado e o retorno, e transmite em lote por mTLS, respeitando
  a homogeneidade de grupo (1 tabelas, 2 não periódicos, 3 periódicos);
- importa o XML transmitido por terceiros, para consulta e conferência — o modo
  auditoria, que é como uma empresa que terceirizou a folha acompanha o que foi
  declarado em seu nome;
- registra **quem declara cada família** de eventos, para que o Odoo não dispute
  a mesma chave de evento com a contabilidade, o BPO de folha ou o fornecedor de
  SST.

Eventos habilitados hoje: tabelas (S-1000, S-1005, S-1010, S-1020, S-1070),
trabalhador (S-2200, S-2299), folha (S-1200, S-1210, S-1298, S-1299) e exclusão
(S-3000). Os outros 38 leiautes existem como modelos abstratos no `_spec` e são
publicados como módulos próprios quando uma empresa precisa deles (SST, TSVE,
processos trabalhistas): habilitar um evento é uma execução do gerador, não
código novo.

**Onde fica a fronteira.** O núcleo periódico — S-1200, S-1210, S-1298 e S-1299 —
mora aqui porque **todo declarante com empregados o declara todo mês**: separá-lo
num módulo não mudaria o que a empresa instala, só o nome da dependência. O que
é opcional é *família*: RPPS, produção rural, avulsos (S-1202/1207/1260/1270/
1280), SST, TSVE, processos, beneficiários de entes públicos — cada uma num
módulo próprio, porque cada uma custa o seu esquema de tabelas e nem toda empresa
declara todas.

A integração com os módulos de folha da OCA será feita, quando existir, num
`l10n_br_esocial_payroll`: ele preenche estes mesmos eventos a partir de
`hr.payslip` em vez de reescrevê-los. Este módulo não depende dele nem de
`payroll` — os eventos são preenchidos à mão, importados, ou por esse módulo.

Decisões que o módulo assume, e que valem para qualquer extensão:

- **o evento declarado congela.** Depois de assinado, o payload não é editável:
  o lote transmite o XML guardado, portanto uma edição silenciosa declararia
  outra coisa. Correção é retificação (`indRetif=2`) ou exclusão (S-3000);
- **nenhum campo do leiaute é `related`.** O `employee_id`/`contract_id`
  preenchem o evento como *onchange*, só onde está vazio, e param de influir
  depois: renomear um funcionário não reescreve uma admissão já transmitida;
- **sem dependência de folha de pagamento.** A folha no Brasil costuma rodar
  fora do ERP; o módulo instala e opera sem `payroll`, e uma camada de
  remuneração de vocabulário compatível permite que um módulo de folha
  (`l10n_br_esocial_payroll`) preencha os eventos em vez de reescrevê-los.

Licença AGPL-3.
