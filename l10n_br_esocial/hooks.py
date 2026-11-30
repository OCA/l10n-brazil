# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).


def post_init_hook(env):
    """Create the default list/form views of every generated event model.

    The arch is built by spec_driven_model from the spec tree (schema order),
    so the module ships no hand-written view for the events.
    """
    models = (
        env["ir.model"]
        .search([("model", "=like", "l10n_br_esocial.event.%")])
        .mapped("model")
    )
    for model_name in models:
        model = env[model_name]
        if hasattr(model, "_create_default_spec_views"):
            model._create_default_spec_views(env, "l10n_br_esocial")
    _grant_expert_mode(env)


def _grant_expert_mode(env):
    """Put the administrator in the expert group.

    The 50 layout forms live under eSocial > Expert and whoever installs the
    module is the one who fills a document field by field, so the admin joins
    the manager group on install. A data record would re-add the group on every
    ``-u``, overriding an operator who removed it on purpose.
    """
    group = env.ref("l10n_br_esocial.group_esocial_manager", raise_if_not_found=False)
    admin = env.ref("base.user_admin", raise_if_not_found=False)
    if group and admin and group not in admin.groups_id:
        admin.write({"groups_id": [(4, group.id)]})
