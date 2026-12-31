# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).
{
    "name": "Brazilian Payment Gateways",
    "summary": "Common ground of the Brazilian card, Pix and boleto gateways",
    "version": "18.0.1.0.0",
    "category": "Accounting/Payment Providers",
    "author": "KMEE,Odoo Community Association (OCA)",
    "website": "https://github.com/OCA/l10n-brazil",
    "license": "AGPL-3",
    "development_status": "Beta",
    "maintainers": ["mileo"],
    "depends": ["account_payment_installment", "l10n_br_payment"],
    "data": ["views/payment_templates.xml"],
    "assets": {
        "web.assets_frontend": [
            "l10n_br_payment_gateway/static/src/js/card_form.esm.js",
        ],
    },
}
