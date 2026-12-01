Os **totalizadores que o eSocial devolve** ao declarante (S-5001 a S-5503),
guardados para conferência.

Estes leiautes não são eventos que a empresa transmite: o Manual de Orientação
diz, em cada um deles, "quem está obrigado: **não aplicável ao declarante**". O
totalizador chega **dentro do retorno** do evento que o gerou — a tag
`<tot tipo="S-5001">` no retorno do S-1200/S-1210/S-1298/S-1299/S-2299/S-2399 —
ou no arquivo baixado pela tela de eSocial Download.

Por isso este módulo tem **uma tabela**, e não oito eventos transmissíveis: o
que a empresa precisa é guardar o que o ambiente apurou e comparar com o que
declarou, antes de fechar o mês seguinte.

- **S-5001** bases da contribuição previdenciária por trabalhador;
- **S-5002** IRRF do beneficiário;
- **S-5003** bases do FGTS;
- **S-5011** contribuições sociais consolidadas;
- **S-5012** IRRF consolidado;
- **S-5013** FGTS consolidado;
- **S-5501** tributos de processo trabalhista;
- **S-5503** FGTS de processo trabalhista.

Cada linha guarda o tipo, a competência, o recibo do evento, a inscrição, a soma
dos valores (`vlr*`) e o **fragmento recebido** — que é a única cópia fiel do que
o ambiente calculou, e continua legível quando a nota orientadora mudar o
leiaute.

Licença AGPL-3.
