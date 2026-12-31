# Copyright 2026 - TODAY, Cristiano Mafra Junior <cristiano.mafra@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

{
    "name": "Impostos Manuais Fiscal Brasil",
    "summary": "Manual base and value for Brazilian taxes on fiscal lines",
    "category": "Localisation",
    "license": "AGPL-3",
    "author": "Escodoo,Odoo Community Association (OCA)",
    "maintainers": ["CristianoMafraJunior", "marcelsavegnago"],
    "website": "https://github.com/OCA/l10n-brazil",
    "development_status": "Beta",
    "version": "18.0.1.0.1",
    "depends": [
        "l10n_br_fiscal",
        "l10n_br_sale",
        "l10n_br_purchase",
        "l10n_br_contract",
        "l10n_br_stock_account",
        "l10n_br_sale_blanket_order",
        "l10n_br_purchase_blanket_order",
    ],
    "data": [
        "views/document_line_mixin_view.xml",
        "views/operation_line_view.xml",
    ],
}
