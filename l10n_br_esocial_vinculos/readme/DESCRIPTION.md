Os eventos que alteram ou interrompem o vínculo de um trabalhador já
admitido, como módulo próprio que se pluga no `l10n_br_esocial`.

A admissão (S-2200) e o desligamento (S-2299) vivem no módulo base porque toda
empresa os declara. O que acontece *entre* os dois muda conforme a operação: nem
todo mundo cede funcionário para outra empresa, afasta por decisão judicial ou
recebe anotação judicial. Por isso esta família é opcional:

- **S-2190** — admissão preliminar (quando os dados completos ainda não estão
  disponíveis);
- **S-2205** — alteração de dados cadastrais;
- **S-2206** — alteração contratual (salário, cargo, jornada);
- **S-2230** — afastamento temporário (doença, acidente, maternidade, férias);
- **S-2231** — cessão de empregado a outra empresa;
- **S-2298** — reintegração;
- **S-8200** e **S-8299** — anotação judicial no trabalhador e sua baixa.

Alteração não é edição: o evento transmitido fica congelado e a mudança é um
evento novo, com data. O S-2206 ainda tem uma consequência prática: quando ele
muda a remuneração, precisa sair antes do S-1200 que a usa.

Licença AGPL-3.
