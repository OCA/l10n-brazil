Os eventos de **saúde e segurança do trabalho** do eSocial (leiaute S-1.3),
como módulo próprio que se pluga no `l10n_br_esocial`.

O eSocial não separa SST por fornecedor: os eventos são do empregador, mesmo
quando quem opera é a clínica ocupacional, o engenheiro de segurança ou o
software de PGR/PCMSO. Este módulo existe para levar essa família a quem precisa
dela sem obrigar todo mundo a instalar 4 leiautes que não usa:

- **S-2210** — Comunicação de Acidente de Trabalho (CAT);
- **S-2220** — Monitoramento da Saúde do Trabalhador (ASO);
- **S-2221** — Exame toxicológico do motorista profissional;
- **S-2240** — Condições ambientais do trabalho e agentes nocivos.

Os eventos são gerados dos XSD oficiais, então cada campo do leiaute existe, é
validado contra o esquema e assinado com o certificado da empresa. Não há
preenchimento automático a partir de um módulo de SST do Odoo: o evento é
preenchido à mão, importado do sistema do fornecedor ou preenchido por uma
extensão própria — a estrutura e o envelope são nossos, os valores são de quem
declara.

Prazo: a CAT até o primeiro dia útil seguinte ao acidente (imediatamente em caso
de óbito); as demais até o dia 15 do mês seguinte ao exame ou à admissão.

Licença AGPL-3.
