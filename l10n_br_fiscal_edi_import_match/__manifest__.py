# Copyright (C) 2026  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html
{
    "name": "Fiscal EDI Import Match",
    "summary": "Match the lines of an imported fiscal document with the "
    "documents that already exist: purchase orders and receipts",
    "version": "16.0.1.0.0",
    "category": "Localisation",
    "license": "AGPL-3",
    "author": "Akretion,Odoo Community Association (OCA)",
    "maintainers": ["rvalyi"],
    "website": "https://github.com/OCA/l10n-brazil",
    "development_status": "Beta",
    "depends": [
        # a fiscal document concern: kept out of the base EDI module, which
        # every Brazilian electronic document user installs, because only a
        # company buying on purchase orders or receiving goods has anything
        # to match.  purchase and stock are soft dependencies: the candidate
        # sources are built from the models actually installed.
        "l10n_br_fiscal_edi",
    ],
    "data": [
        "views/document_import_match_candidate_view.xml",
        # the wizard and its line table belong to l10n_br_fiscal: this module
        # only decorates them, so it needs no view of its own per document type
        "views/document_import_wizard_view.xml",
        "security/ir.model.access.csv",
        "security/ir_rule.xml",
    ],
    "post_init_hook": "post_init_hook",
    "uninstall_hook": "uninstall_hook",
    "installable": True,
}
