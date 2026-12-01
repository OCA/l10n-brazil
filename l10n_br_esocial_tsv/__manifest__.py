# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
{
    "name": "eSocial: trabalhador sem vínculo de emprego (TSVE)",
    "summary": "S-2300, S-2306 e S-2399: sócios, autônomos e contribuintes individuais",
    "version": "18.0.1.0.0",
    "category": "Localization",
    "website": "https://github.com/OCA/l10n-brazil",
    "author": "Akretion, Odoo Community Association (OCA)",
    "license": "AGPL-3",
    "depends": ["l10n_br_esocial"],
    "data": [
        "security/ir.model.access.csv",
        "views/esocial_events.xml",
    ],
    "post_init_hook": "post_init_hook",
    "installable": True,
}
