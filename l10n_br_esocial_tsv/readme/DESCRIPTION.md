Os eventos de **trabalhador sem vínculo de emprego** (TSVE) do eSocial, como
módulo próprio que se pluga no `l10n_br_esocial`.

TSVE é a população que não tem carteira assinada mas gera contribuição
previdenciária: sócio, diretor não empregado, autônomo, contribuinte individual
que presta serviço à empresa, estagiário em alguns casos e o bolsista. Quem
declara é o **tomador do serviço**, mesmo que a pessoa não seja funcionária:

- **S-2300** — início da prestação (identificação, categoria, remuneração);
- **S-2306** — alteração do contrato de trabalho do TSVE;
- **S-2399** — término.

Como não há `hr.employee` por trás — a pessoa é sócia ou prestadora, não
funcionária — os eventos são preenchidos à mão ou por uma extensão sua (por
exemplo a partir de `res.partner` e dos contratos de prestação de serviço). Não
há preenchimento automático porque adivinhar a categoria (tabela 1) é justamente
o erro que gera rejeição.

Licença AGPL-3.
