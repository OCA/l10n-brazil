# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
import logging

from werkzeug.exceptions import Forbidden

from odoo import _, http
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.payment import utils as payment_utils

from ..const import PAGSEGURO

_logger = logging.getLogger(__name__)


class PagseguroController(http.Controller):
    _webhook_url = "/payment/pagseguro/webhook"

    @http.route("/payment/pagseguro/payment", type="json", auth="public")
    def pagseguro_payment(
        self,
        reference,
        partner_id,
        access_token,
        encrypted_card=None,
        card_holder=None,
        authentication_id=None,
    ):
        """Make the payment request of a transaction and handle the answer.

        :param str reference: The reference of the transaction.
        :param int partner_id: The partner making the transaction.
        :param str access_token: The access token that verifies the values.
        :param str encrypted_card: The card encrypted by the PagBank SDK (card only).
        :param str card_holder: The name on the card.
        :param str authentication_id: The id of the 3DS authentication, if any.
        :raise ValidationError: If the request is tampered or the payment fails.
        """
        if not payment_utils.check_access_token(access_token, reference, partner_id):
            raise ValidationError(
                _("PagSeguro: Received tampered payment request data.")
            )
        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search([("reference", "=", reference), ("provider_code", "=", PAGSEGURO)])
        )
        if not tx_sudo:
            raise ValidationError(
                _("PagSeguro: No transaction found matching reference %s.", reference)
            )
        # Lock the row: a second request must not charge the payer twice.
        tx_sudo.env.cr.execute(
            "SELECT 1 FROM payment_transaction WHERE id = %s FOR NO KEY UPDATE",
            [tx_sudo.id],
        )
        tx_sudo.invalidate_recordset(["state"])
        if tx_sudo.state != "draft":
            raise ValidationError(_("PagSeguro: This payment was already processed."))
        tx_sudo._pagseguro_process_payment(
            encrypted_card=encrypted_card,
            card_holder=card_holder,
            authentication_id=authentication_id,
        )

    @http.route(_webhook_url, type="http", methods=["POST"], auth="public", csrf=False)
    def pagseguro_webhook(self):
        """Process the notification of a charge.

        PagBank signs the body with the token of the account: the SHA-256 of
        `{token}-{body}` comes in the `x-authenticity-token` header.

        :return: An empty answer to acknowledge the notification.
        """
        raw_body = request.httprequest.get_data(as_text=True)
        try:
            data = json.loads(raw_body)
        except ValueError:
            return request.make_response("", status=400)
        Transaction = request.env["payment.transaction"].sudo()
        try:
            tx_sudo = Transaction._get_tx_from_notification_data(PAGSEGURO, data)
        except ValidationError:
            _logger.info("notification of a charge unknown here ignored")
            return request.make_response("")  # Acknowledged: nothing to retry.
        signature = request.httprequest.headers.get("x-authenticity-token")
        if not tx_sudo.provider_id._pagseguro_check_signature(raw_body, signature):
            _logger.info("notification with an invalid signature refused")
            raise Forbidden()
        _logger.info("notification received from PagBank for %s", tx_sudo.reference)
        try:
            tx_sudo._handle_notification_data(PAGSEGURO, data)
        except ValidationError:
            _logger.exception("unable to handle the notification; acknowledged anyway")
        return request.make_response("")
