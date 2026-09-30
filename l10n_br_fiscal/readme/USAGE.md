Você pode criar documentos fiscais direitamente pelo menu fiscal, mas a
princípio você vai pilotar a criação de documentos fiscais a partir dos
invoices Odoo, usando módulos adicionais como l10n_br_account,
l10n_br_sale, l10n_br_purchase...

Na maioria dos leiautes de NFS-e a nota declara um único serviço. Um
documento de serviço emitido pela empresa só é confirmado quando todas as
linhas têm o mesmo item da LC 116, códigos de tributação, NBS, local da
prestação, exigibilidade e alíquotas do ISS (inclusive a retenção) e
classificação e CST do IBS e da CBS. Caso contrário, a confirmação é
recusada e a mensagem lista as linhas de cada serviço. Documentos de
fornecedor não passam por essa conferência.

Na linha da operação fiscal, o campo "Include other values in tax base" define se
frete, seguro e outras despesas entram na base de cálculo. Com "Defined In Tax" vale a
configuração de cada grupo de imposto. Com "Include" ou "Do not Include" a escolha vale
para todos os impostos da linha: com "Do not Include" esses valores saem também da base
do ICMS e do IBS/CBS, e com "Include" entram também na base do ISSQN e das retenções.
