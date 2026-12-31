# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "Payment Provider: Pagar.me",
    "summary": "Pagar.me (Stone) e-commerce gateway: card in installments with 3DS, "
    "Pix and boleto",
    "version": "18.0.1.0.0",
    "category": "Accounting/Payment Providers",
    "author": "KMEE, Odoo Community Association (OCA)",
    "website": "https://github.com/OCA/l10n-brazil",
    "license": "AGPL-3",
    "development_status": "Beta",
    "maintainers": ["mileo"],
    "depends": ["payment_installment", "l10n_br_payment_gateway"],
    "data": [
        "views/payment_pagarme_templates.xml",
        "views/payment_provider_views.xml",
        "data/payment_provider_data.xml",
    ],
    "assets": {
        "web.assets_frontend": [
            "payment_pagarme/static/src/js/payment_form.esm.js",
        ],
    },
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
}
