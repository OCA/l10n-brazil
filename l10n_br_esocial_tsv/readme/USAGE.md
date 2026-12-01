## Instalação

Instale depois do `l10n_br_esocial`. A família aparece em *eSocial > Sem vínculo
de emprego*.

## Declarar um TSVE

1. Escolha *Início (S-2300)* e informe CPF, categoria (tabela 1), data de início
   e a remuneração, quando houver.
2. **Gerar XML assinado**; depois disso o payload fica congelado.
3. Leve ao lote: TSVE são eventos **não periódicos** (grupo 2), com prazo até o
   dia 15 do mês seguinte ao início da prestação.
4. Alteração e término são eventos próprios (S-2306, S-2399), não edições do
   S-2300.

## Categoria (tabela 1) não é chute

A categoria do TSVE (721, 722, 723, 731, 771, 901...) depende de quem é a pessoa
e do tipo de contrato, e é ela que define a contribuição. O módulo não preenche
nem infere: escolha a categoria correta no cadastro do trabalhador.

## Quando outro sistema declara

Se a contabilidade declara os TSVE, registre em *Configuração > Quem declara* a
família **Sem vínculo de emprego (TSVE)** como *Por terceiro*. O lote passa a
recusar esses eventos, e você pode importar o que foi transmitido para consulta.
