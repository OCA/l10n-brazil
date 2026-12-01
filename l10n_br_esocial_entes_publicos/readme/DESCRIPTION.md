O cadastro de beneficiários de entes públicos (RPPS) e as
alterações, reativações e términos desse vínculo.

São eventos de quem paga benefício previdenciário próprio — estado, município,
fundos de previdência — e não da empresa comum:

- **S-2400** — cadastro do beneficiário;
- **S-2405** — alteração do cadastro do beneficiário;
- **S-2410** — cadastro do beneficiário do RPPS;
- **S-2416** — alteração de dados do beneficiário do RPPS;
- **S-2418** — reativação de beneficiário;
- **S-2420** — término do benefício.

Nenhum deles tem preenchimento automático: não existe entidade de benefício no
Odoo padrão. O evento é o registro persistente com os campos do leiaute, validado
contra o XSD e assinado — dados estruturados hoje, integração depois, se precisar.

Licença AGPL-3.
