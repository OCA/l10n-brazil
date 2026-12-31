# Copyright (C) 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from openupgradelib import openupgrade


@openupgrade.migrate()
def migrate(env, version):
    model = "l10n_br_fiscal.operation.line"
    table = "l10n_br_fiscal_operation_line"
    openupgrade.rename_fields(
        env,
        [
            (model, table, "product_type", "product_types"),
            (model, table, "icms_origin", "icms_origins"),
        ],
    )
