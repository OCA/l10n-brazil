# Copyright 2026 - TODAY, Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from odoo import http
from odoo.tools import config

from .constants import WEBHOOK_ROUTE

_logger = logging.getLogger(__name__)


def post_load():
    """Resolve the database from the ``db`` query parameter on the webhook.

    The tax administration calls the callback without an Odoo session. The
    ``db`` query parameter is accepted only when the server allows listing
    databases, and only for a name that passes ``dbfilter``. With
    ``list_db = False`` the route leaves the database unresolved, and a
    sessionless request answers 404 unless Odoo already selected the database.
    """
    _logger.info(
        "Apply Request._get_session_and_dbname monkey patch to capture db"
        " on the CBS assessment webhook"
    )
    _get_session_and_dbname_orig = http.Request._get_session_and_dbname

    def _get_session_and_dbname(self):
        session, dbname = _get_session_and_dbname_orig(self)
        path = self.httprequest.path or ""
        candidate = self.httprequest.args.get("db")
        if not dbname and candidate and path.startswith(f"{WEBHOOK_ROUTE}/"):
            host = self.httprequest.environ.get("HTTP_HOST")
            if candidate in http.db_list(force=config["list_db"], host=host):
                dbname = candidate
                session.db = candidate
        return session, dbname

    http.Request._get_session_and_dbname = _get_session_and_dbname
