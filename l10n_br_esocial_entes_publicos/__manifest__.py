# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).
{
    "name": "eSocial: beneficiários de entes públicos",
    "summary": "S-2400, S-2405, S-2410, S-2416, S-2418, S-2420",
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
