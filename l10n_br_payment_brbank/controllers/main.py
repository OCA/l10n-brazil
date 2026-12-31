# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging

from odoo import http
from odoo.http import request

from odoo.addons.l10n_br_bank_connection.controllers.main import (
    dispatch_webhook,
    token_matches,
)
from odoo.addons.l10n_br_payment.controllers.main import BoletoPortal

from ..models.payment_provider import BRBANK, WEBHOOK_ROUTE

_logger = logging.getLogger(__name__)


class BrbankWebhookController(http.Controller):
    @http.route(
        WEBHOOK_ROUTE + "/<int:provider_id>/<string:token>",
        type="http",
        auth="public",
        methods=["POST"],
        csrf=False,
        save_session=False,
    )
    def brbank_webhook(self, provider_id, token, **kwargs):
        """Alias of the connection webhook, for URLs already registered at the banks."""
        provider = request.env["payment.provider"].sudo().browse(provider_id).exists()
        connection = (
            provider.brbank_connection_id
            if provider and provider.code == BRBANK and provider.state != "disabled"
            else provider.brbank_connection_id.browse()
        )
        expected = connection.webhook_token if connection.active else ""
        if not token_matches(expected, token):
            return request.make_response("", status=404)
        return dispatch_webhook(connection)


class BrbankPortal(BoletoPortal):
    @http.route(
        "/my/invoices/<int:invoice_id>/brbank/<int:transaction_id>",
        type="http",
        auth="public",
    )
    def portal_brbank_boleto(
        self, invoice_id, transaction_id, access_token=None, download=False, **kw
    ):
        """Alias of the boleto PDF route of l10n_br_payment, for links already sent."""
        return self.portal_boleto_pdf(
            invoice_id, transaction_id, access_token=access_token, download=download
        )
