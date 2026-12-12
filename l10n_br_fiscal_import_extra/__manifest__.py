# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

{
    "name": "Extra Fiscal Document Import",
    "summary": (
        "Import utility/telco fiscal documents (NF3e, NFAg, NFGas, NFCom...) "
        "as l10n_br_fiscal.document and account.move for SPED bookkeeping"
    ),
    "category": "Localisation",
    "license": "AGPL-3",
    "author": "Akretion, Odoo Community Association (OCA)",
    "maintainers": ["rvalyi"],
    "website": "https://github.com/OCA/l10n-brazil",
    "development_status": "Alpha",
    "version": "16.0.1.0.0",
    "depends": [
        "l10n_br_fiscal",
    ],
    "external_dependencies": {
        "python": ["nfelib>=3.4.0"],
    },
    "data": [
        # Data
        "data/l10n_br_fiscal.document.type.csv",
        # Views
        "views/document_view.xml",
    ],
}
