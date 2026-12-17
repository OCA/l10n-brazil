# Copyright 2023 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

{
    "name": "NFS-e (FocusNFE)",
    "summary": """
        NFS-e (FocusNFE)""",
    "version": "16.0.3.5.0",
    "license": "AGPL-3",
    "author": "KMEE, Escodoo, Odoo Community Association (OCA)",
    "maintainers": [
        "AndreMarcos",
        "mileo",
        "ygcarvalh",
        "marcelsavegnago",
        "CristianoMafraJunior",
    ],
    "website": "https://github.com/OCA/l10n-brazil",
    "development_status": "Beta",
    "depends": [
        "l10n_br_nfse",
        "l10n_br_fiscal_edi",
    ],
    "data": [
        "views/res_company.xml",
        "views/document_view.xml",
        "data/l10n_br_nfse_focus_cron.xml",
    ],
}
