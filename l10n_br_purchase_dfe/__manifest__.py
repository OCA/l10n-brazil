# Copyright 2026 Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
{
    "name": "Brazilian Localization Purchase from DF-e",
    "summary": "Generate a draft purchase order from an inbox fiscal document",
    "version": "18.0.1.1.0",
    "license": "AGPL-3",
    "author": "Escodoo, Odoo Community Association (OCA)",
    "maintainers": ["marcelsavegnago"],
    "website": "https://github.com/OCA/l10n-brazil",
    "development_status": "Alpha",
    "category": "Localization",
    "depends": ["l10n_br_purchase", "l10n_br_fiscal_dfe"],
    "data": [
        "security/ir.model.access.csv",
        "data/mail_activity_type.xml",
        "views/dfe_document_views.xml",
        "views/purchase_order_views.xml",
        "wizards/purchase_wizard_views.xml",
    ],
    "auto_install": True,
    "installable": True,
    "post_init_hook": "post_init_hook",
}
