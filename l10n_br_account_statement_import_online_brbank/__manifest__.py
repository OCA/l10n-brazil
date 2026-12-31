# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "Online Bank Statements: Brazilian Banks (brbank)",
    "summary": "Import bank statements from the API of Brazilian banks with the "
    "brbank library",
    "version": "18.0.1.0.0",
    "license": "AGPL-3",
    "author": "KMEE,Odoo Community Association (OCA)",
    "maintainers": ["mileo"],
    "website": "https://github.com/OCA/l10n-brazil",
    "development_status": "Beta",
    "category": "Localization",
    "depends": [
        "account_statement_import_online",
        "l10n_br_bank_connection",
    ],
    # Module name only: a version specifier here breaks the import check.
    "external_dependencies": {"python": ["brbank"]},
    "data": [
        "views/online_bank_statement_provider_views.xml",
    ],
}
