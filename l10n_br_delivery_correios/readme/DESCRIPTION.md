*(summary: Correios delivery provider based on the CWS REST API, with
freight quotation, pre-posting and PDF shipping labels)*

Este módulo adiciona os **Correios** como provedor de entrega
(`delivery.carrier`), integrando o Odoo à **API REST dos Correios (CWS -
Correios Web Services)**, sucessora do antigo SIGEP Web (SOAP).

Com ele é possível, a partir do pedido de venda e da expedição:

> - cotar o frete (API Preço) com prazo estimado (API Prazo);
> - gerar a **pré-postagem** e obter o código de rastreio;
> - escolher serviço (SEDEX, PAC...), formato da embalagem e **valor
>   declarado (seguro)** por entrega, através de um assistente;
> - gerar e anexar a **etiqueta/rótulo em PDF** ao documento;
> - cancelar a pré-postagem e rastrear o objeto.

O módulo estende o `l10n_br_delivery`, reaproveitando o framework de
entrega da localização brasileira.
