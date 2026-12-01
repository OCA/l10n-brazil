## Instalação

Instale depois do `l10n_br_esocial`. As entradas aparecem em *eSocial > Entes
públicos e beneficiários*.

## Quem usa

Somente o declarante que paga benefício de RPPS. Se a empresa é privada e o INSS
paga a aposentadoria, esta família não se aplica: o beneficiário do RGPS chega
ao eSocial pelo próprio INSS, não pelo declarante.

## Fluxo

1. Cadastre o beneficiário (S-2400/S-2410) com CPF, dados pessoais e o benefício.
2. Alterações são eventos próprios (S-2405/S-2416), com data de efeito; o
   cadastro transmitido não é editado.
3. Reativação e término (S-2418/S-2420) fecham o ciclo.
4. Assine e transmita pelo lote (grupo 2, não periódicos).

## Integração

O módulo não conhece nenhum cadastro de benefício do Odoo: os campos são do
leiaute. Uma extensão pode preenchê-los a partir do seu próprio modelo antes de
assinar, do mesmo jeito que uma extensão de folha preenche o S-1200.
