# Copyright (C) 2026 KMEE
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from openupgradelib import openupgrade


@openupgrade.migrate()
def migrate(env, version):
    # the post-migration recomputes the names, which are no longer unique
    openupgrade.delete_sql_constraint_safely(
        env,
        "l10n_br_fiscal_notification",
        "l10n_br_fiscal_document_email",
        "name_company_unique",
    )
