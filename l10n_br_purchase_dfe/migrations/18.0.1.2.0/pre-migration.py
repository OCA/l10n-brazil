# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from openupgradelib import openupgrade


@openupgrade.migrate()
def migrate(env, version):
    """Copy the former single DF-e link onto the many-to-many relation."""
    if not openupgrade.column_exists(env.cr, "purchase_order", "dfe_document_id"):
        return
    if not openupgrade.table_exists(env.cr, "purchase_order_dfe_document_rel"):
        openupgrade.logged_query(
            env.cr,
            """
            CREATE TABLE purchase_order_dfe_document_rel (
                order_id INTEGER NOT NULL,
                document_id INTEGER NOT NULL,
                PRIMARY KEY (document_id, order_id)
            )
            """,
        )
    openupgrade.logged_query(
        env.cr,
        """
        INSERT INTO purchase_order_dfe_document_rel (order_id, document_id)
        SELECT id, dfe_document_id
          FROM purchase_order
         WHERE dfe_document_id IS NOT NULL
        ON CONFLICT DO NOTHING
        """,
    )
