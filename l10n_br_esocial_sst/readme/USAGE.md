## Instalação

Instale este módulo depois do `l10n_br_esocial`: ele não declara menu raiz nem
tabelas próprias de configuração. A família SST aparece em *eSocial > Saúde e
segurança do trabalho*.

## Declarar uma CAT

1. *eSocial > Saúde e segurança do trabalho > CAT (S-2210)*, crie o evento.
2. Preencha a identificação do trabalhador (CPF), o acidente (data, hora, tipo,
   parte do corpo atingida) e o afastamento, se houver.
3. **Gerar XML assinado** — o evento é validado contra o XSD e assinado. Depois
   disso o payload fica congelado.
4. Leve ao lote em *Transmissão e retorno > Lotes* (grupo 2, não periódicos).

A CAT tem prazo de um dia útil: o evento deve estar assinado antes do lote, e o
lote antes do prazo.

## Quando o SST é de terceiro

Se a clínica ou o fornecedor de SST transmite em nome da empresa, registre isso
em *eSocial > Configuração > Quem declara*: família **Saúde e segurança do
trabalho**, tipo *Por terceiro*, com o parceiro e o perfil de procuração *SST*.
A partir daí o lote recusa transmitir esses eventos — a empresa continua
responsável, mas não disputa a chave do evento com quem já declarou.

## Importar o que o fornecedor transmitiu

*Transmissão e retorno > Importar XML* aceita o XML ou o retorno com os recibos:
o evento fica no Odoo com a situação e o recibo originais, para conferência e
para o histórico quando o contrato terminar.

## Limites

O módulo valida o leiaute, não as regras de negócio (R-xxxx), que só voltam do
eSocial. Ele também não lê PGR, PCMSO nem exames de um módulo de SST do Odoo:
esse vínculo, se você quiser, é uma extensão sua (preenchendo os campos do
evento em rascunho antes de assinar).
