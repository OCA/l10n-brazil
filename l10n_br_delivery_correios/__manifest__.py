# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "Brazilian Localization Delivery - Correios (CWS)",
    "summary": """Correios delivery provider (CWS REST API): freight quotation,
        pre-posting (pré-postagem) and PDF shipping labels.""",
    "version": "16.0.1.0.0",
    "category": "Localization",
    "license": "AGPL-3",
    "author": "KMEE, Odoo Community Association (OCA)",
    "maintainers": ["AndreMarcos"],
    "website": "https://github.com/OCA/l10n-brazil",
    "development_status": "Beta",
    "depends": [
        "l10n_br_delivery",
    ],
    "external_dependencies": {
        "python": ["requests"],
    },
    "data": [
        "security/ir.model.access.csv",
        "security/correios_security.xml",
        "views/correios_service_views.xml",
        "views/delivery_carrier_views.xml",
        "views/stock_picking_views.xml",
        "views/sale_order_views.xml",
        "wizard/correios_prepostagem_wizard_views.xml",
    ],
    "demo": [
        "demo/delivery_carrier_demo.xml",
    ],
    "installable": True,
}
