# Copyright 2026 Escodoo
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
{
    "name": "DF-e Emitter Access",
    "summary": "Restrict DF-e visibility by issuer CNPJ or CPF",
    "version": "18.0.1.0.0",
    "category": "Localization",
    "license": "AGPL-3",
    "author": "Escodoo, Odoo Community Association (OCA)",
    "maintainers": ["marcelsavegnago"],
    "website": "https://github.com/OCA/l10n-brazil",
    "development_status": "Beta",
    "depends": ["l10n_br_fiscal_dfe"],
    "data": [
        "security/dfe_emitter_access_security.xml",
        "security/ir.model.access.csv",
        "views/dfe_emitter_access_views.xml",
    ],
    "installable": True,
}
