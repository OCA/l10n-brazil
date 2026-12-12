# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

{
    "name": "Brazilian Localization Purchase Deposit",
    "summary": "Vendor deposit bills with the Brazilian fiscal documents",
    "category": "Localisation",
    "version": "18.0.1.0.0",
    "license": "AGPL-3",
    "author": "KMEE, Odoo Community Association (OCA)",
    "maintainers": ["mileo"],
    "website": "https://github.com/OCA/l10n-brazil",
    "development_status": "Beta",
    "depends": [
        "l10n_br_purchase",
        "purchase_deposit",
    ],
    "data": [
        "views/purchase_make_invoice_advance_views.xml",
    ],
    "installable": True,
    "auto_install": True,
}
