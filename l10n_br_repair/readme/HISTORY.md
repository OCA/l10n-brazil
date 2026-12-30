## 20.0.1.0.0 (2026-12-30)

- \[MIG\] Migração para a versão 20.
- Variáveis dos `t-call` do relatório passadas como atributos, conforme o Odoo 20.
- A operação fiscal das linhas de venda geradas pelo reparo é preenchida em
  `sale.order.line.create`, pois o hook `_prepare_repair_so_line_vals` foi
  removido no Odoo 20.

## 18.0.1.0.0

The repair order of Odoo 17.0+ has no own invoicing (no repair lines,
fees nor invoice): the fiscal integration now goes through the sale
order created from the repair (l10n_br_sale).
