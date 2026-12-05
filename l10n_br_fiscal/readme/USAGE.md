Você pode criar documentos fiscais direitamente pelo menu fiscal, mas a
princípio você vai pilotar a criação de documentos fiscais a partir dos
invoices Odoo, usando módulos adicionais como l10n_br_account,
l10n_br_sale, l10n_br_purchase...

Na operação de locação de bens móveis (`LOCACAO`), o produto faturado é o
aluguel, cadastrado como serviço (tipo fiscal 09, ISSQN). A linha da operação
só aceita produto de ISSQN: um produto de mercadoria não encontra linha, para
que a NFS-e do aluguel não leve ICMS nem IPI.
