## 20.0.1.0.0 (2026-12-30)

- \[MIG\] Migração para a versão 20.
- Permissões e regras de multiempresa migradas para `security/ir.access.csv`.
- Anexos XML passaram a usar o campo `raw` do Odoo 20.
- Ícones das views e do template OWL migrados para Material Symbols.
- `res.users.dfe_notification` passou a usar `user_writeable=True`, pois o
  Odoo 20 removeu `SELF_READABLE_FIELDS`/`SELF_WRITEABLE_FIELDS`.
