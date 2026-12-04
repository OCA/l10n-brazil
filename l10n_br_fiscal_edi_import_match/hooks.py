# Copyright (C) 2026  Raphaël Valyi - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import logging

from odoo import SUPERUSER_ID, api, tools

from .wizards.document_import_match_candidate import CANDIDATE_VIEW_PARAM

_logger = logging.getLogger(__name__)


def post_init_hook(cr, registry):
    # The candidate SQL view is built conditionally from the optional
    # purchase/stock models. At module-graph time those models are not in
    # the registry yet, so the view was created empty: rebuild it with the
    # full registry.
    env = api.Environment(cr, SUPERUSER_ID, {})
    env["l10n_br_fiscal.document.import.match.candidate"].refresh_view()


def uninstall_hook(cr, registry):
    # The SQL view references optional purchase/stock tables: leaving it
    # behind after uninstall would make those tables impossible to drop and
    # keep an orphan dependency in the database.
    env = api.Environment(cr, SUPERUSER_ID, {})
    candidate_model = env.get("l10n_br_fiscal.document.import.match.candidate")
    table = (
        candidate_model._table
        if candidate_model is not None
        else "l10n_br_fiscal_document_import_match_candidate"
    )
    tools.drop_view_if_exists(cr, table)
    env["ir.config_parameter"].sudo().search(
        [("key", "=", CANDIDATE_VIEW_PARAM)]
    ).unlink()
