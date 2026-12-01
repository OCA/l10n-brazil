{
    "name": "eSocial events",
    "summary": "eSocial events with their generated leiaute fields",
    "version": "18.0.1.0.0",
    "author": "Akretion, Odoo Community Association (OCA)",
    "license": "AGPL-3",
    "category": "Human Resources",
    "depends": [
        "mail",
        "l10n_br_esocial_spec",
        "spec_driven_model",
        # the events and the remuneração reference the employee/contract and
        # their BR fields (CPF, cargo, categoria)
        "l10n_br_hr",
        "l10n_br_hr_contract",
    ],
    "data": [
        "security/esocial_security.xml",
        "security/ir.model.access.csv",
        "views/esocial_events.xml",
        "views/rubrica_views.xml",
        "views/lote_views.xml",
        "views/remuneracao_views.xml",
        "views/declarante_views.xml",
        "views/tarefas_views.xml",
    ],
    "external_dependencies": {"python": ["esociallib"]},
    "post_init_hook": "post_init_hook",
    "installable": True,
    "application": False,
    "development_status": "Alpha",
    "maintainers": ["rvalyi"],
    "website": "https://github.com/OCA/l10n-brazil",
}
