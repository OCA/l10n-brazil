Na atualização para a 18.0.1.8.0, o campo `cpf` do colaborador é
renomeado para `vat` (`related` ao `vat` do contato de trabalho,
seguindo a convenção do `l10n_br_base` e do núcleo do Odoo). Ajustes
em módulos privados que leem ou gravam `employee.cpf` devem passar a
usar `employee.vat`. O valor armazenado não muda de lugar: ele sempre
residiu no `vat` do `res.partner` do contato de trabalho.

A partir da 18.0.1.11.0, o `vat` do colaborador de empresa brasileira é
sempre validado como CPF, inclusive para estrangeiros, porque o CPF é o
identificador obrigatório do trabalhador no eSocial. O campo pode ficar
vazio. Colaboradores com documento estrangeiro no `vat` passam a receber
erro de validação na próxima alteração do `vat`, da nacionalidade ou da
empresa: mova o documento para o campo de passaporte (`passport_id`).
