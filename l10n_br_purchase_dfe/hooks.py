# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

"""Give purchase users the NF-e schema rights used by XML import.

``l10n_br_nfe`` is optional and may be installed later. The payment
detail ``nfe.40.detpag`` is created while the vendor bill is imported,
and NFe User is the group that currently holds that create right.
"""


def ensure_purchase_user_nfe_access(env):
    """Mirror NFe User access on ``nfe.40.*`` models for purchase users."""
    group = env.ref("purchase.group_purchase_user", raise_if_not_found=False)
    nfe_group = env.ref("l10n_br_nfe.group_user", raise_if_not_found=False)
    if not group or not nfe_group:
        return
    access_model = env["ir.model.access"].sudo()
    nfe_access = access_model.search(
        [
            ("group_id", "=", nfe_group.id),
            ("model_id.model", "=like", "nfe.40.%"),
        ]
    )
    for source in nfe_access:
        values = {
            "name": f"{source.model_id.model}.purchase.user",
            "model_id": source.model_id.id,
            "group_id": group.id,
            "perm_read": source.perm_read,
            "perm_write": source.perm_write,
            "perm_create": source.perm_create,
            "perm_unlink": source.perm_unlink,
        }
        current = access_model.search(
            [
                ("model_id", "=", source.model_id.id),
                ("group_id", "=", group.id),
            ],
            limit=1,
        )
        if current:
            current.write(values)
        else:
            access_model.create(values)


def post_init_hook(env):
    ensure_purchase_user_nfe_access(env)
