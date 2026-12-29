# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

"""Give purchase users the extra rights used by XML import.

``l10n_br_nfe``, ``l10n_br_cte`` and ``l10n_br_mdfe`` are optional and may
be installed later. Creating the fiscal document writes the authorized
XML download partners of those modules, and the NF-e payment detail
``nfe.40.detpag`` is created while the vendor bill is imported.
``account_commission_oca`` is also optional. The vendor bill form then
reads invoice line agents and the commission assigned to them.
``account_payment_order`` is optional too. The same form reads payment
lines when that module is installed.
"""

# Fiscal User is the group that currently holds create on these models.
# Purchase XML import creates the same rows and must not require that group.
_AUTXML_MODELS = (
    "l10n_br_nfe.autxml",
    "l10n_br_cte.autxml",
    "l10n_br_mdfe.autxml",
)

# The vendor bill Form reads these models when invoice commission is installed.
_INVOICE_COMMISSION_MODELS = (
    "account.invoice.line.agent",
    "commission",
    "commission.section",
)

# The vendor bill Form reads payment lines when payment orders are installed.
# Accounting / Read-only already holds that read right.
_PAYMENT_ORDER_MODELS = ("account.payment.line",)


def _upsert_purchase_user_access(access_model, group, model, values):
    current = access_model.search(
        [
            ("model_id", "=", model.id),
            ("group_id", "=", group.id),
        ],
        limit=1,
    )
    if current:
        current.write(values)
    else:
        access_model.create(values)


def _copy_group_access(env, group, source_group, model_name, access_model):
    if model_name not in env or not source_group:
        return
    source = access_model.search(
        [
            ("group_id", "=", source_group.id),
            ("model_id.model", "=", model_name),
        ],
        limit=1,
    )
    if not source:
        return
    values = {
        "name": f"{model_name}.purchase.user",
        "model_id": source.model_id.id,
        "group_id": group.id,
        "perm_read": source.perm_read,
        "perm_write": source.perm_write,
        "perm_create": source.perm_create,
        "perm_unlink": source.perm_unlink,
    }
    _upsert_purchase_user_access(access_model, group, source.model_id, values)


def _ensure_purchase_user_nfe_schema_access(env, group, nfe_group, access_model):
    """Mirror NFe User access on ``nfe.40.*`` models for purchase users."""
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
        _upsert_purchase_user_access(access_model, group, source.model_id, values)


def _ensure_purchase_user_autxml_access(env, group, access_model):
    """Grant Fiscal User autXML rights used when a fiscal document is created."""
    fiscal_group = env.ref("l10n_br_fiscal.group_user", raise_if_not_found=False)
    for model_name in _AUTXML_MODELS:
        _copy_group_access(env, group, fiscal_group, model_name, access_model)


def _ensure_purchase_user_commission_access(env, group, access_model):
    """Grant invoicing commission rights used by the vendor bill form."""
    invoice_group = env.ref("account.group_account_invoice", raise_if_not_found=False)
    for model_name in _INVOICE_COMMISSION_MODELS:
        _copy_group_access(env, group, invoice_group, model_name, access_model)


def _ensure_purchase_user_payment_access(env, group, access_model):
    """Grant the read right used when the vendor bill form shows payment lines."""
    readonly_group = env.ref("account.group_account_readonly", raise_if_not_found=False)
    for model_name in _PAYMENT_ORDER_MODELS:
        _copy_group_access(env, group, readonly_group, model_name, access_model)


def ensure_purchase_user_nfe_access(env):
    """Grant purchase users the optional rights used by XML import."""
    group = env.ref("purchase.group_purchase_user", raise_if_not_found=False)
    if not group:
        return
    access_model = env["ir.model.access"].sudo()
    nfe_group = env.ref("l10n_br_nfe.group_user", raise_if_not_found=False)
    if nfe_group:
        _ensure_purchase_user_nfe_schema_access(env, group, nfe_group, access_model)
    _ensure_purchase_user_autxml_access(env, group, access_model)
    _ensure_purchase_user_commission_access(env, group, access_model)
    _ensure_purchase_user_payment_access(env, group, access_model)


def post_init_hook(env):
    ensure_purchase_user_nfe_access(env)
