## 20.0

- `security/ir.model.access.csv` foi substituído por `security/ir.access.csv`:
  as permissões e a regra multi-empresa de `l10n_br_nfe.md_event` passaram
  para o modelo único `ir.access` do Odoo 20.
- Campos binários agora lidos como `BinaryValue`: o certificado digital usa
  `content.content` e os anexos usam `raw.content`; a criação de anexos usa
  `raw` em vez de `datas`.
- `ir.config_parameter` passou a usar os acessores tipados `get_bool`,
  `get_str` e `set_bool`.
- O campo `report_file` foi removido das ações de relatório.
- `_compute_choice_icms` retorna `False` em vez de string vazia: o Odoo 20
  não aceita `""` em campos Selection.
- O XPath do fornecedor usa `uom_id` (renomeado de `product_uom_id`).
- `company_type` foi substituído por `is_company`.
- Os ícones FontAwesome foram substituídos por Material Symbols
  (`oi` / `data-icon`).
