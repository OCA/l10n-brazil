# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import pprint

from odoo import _, http
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.payment import utils as payment_utils

from .. import const
from ..utils import redact_payload

_logger = logging.getLogger(__name__)


class CieloController(http.Controller):
    _payment_route = "/payment/cielo/payment"
    _3ds_route = "/payment/cielo/3ds_params"
    _webhook_route = "/payment/cielo/webhook"

    @staticmethod
    def _get_checked_tx(reference, partner_id, access_token):
        """Return the transaction, after checking the values were not altered.

        :raise ValidationError: If the access token is invalid or no transaction
            matches the reference.
        """
        if not payment_utils.check_access_token(access_token, reference, partner_id):
            raise ValidationError(_("Cielo: Received tampered payment request data."))
        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search([("reference", "=", reference), ("provider_code", "=", "cielo")])
        )
        if not tx_sudo:
            raise ValidationError(
                _("Cielo: No transaction found matching reference %s.", reference)
            )
        return tx_sudo

    @http.route(_payment_route, type="json", auth="public")
    def cielo_payment(
        self,
        reference,
        partner_id,
        access_token,
        card_data,
        external_authentication=None,
    ):
        """Make a card payment request and handle the response.

        :param str reference: The reference of the transaction.
        :param int partner_id: The partner making the transaction.
        :param str access_token: The access token used to verify the values.
        :param dict card_data: The card details entered in the inline form.
        :param dict external_authentication: The result of the 3DS script.
        :raise ValidationError: If the access token is invalid.
        """
        tx_sudo = self._get_checked_tx(reference, partner_id, access_token)
        # Lock the transaction: a second request must not charge the card twice.
        tx_sudo.env.cr.execute(
            "SELECT 1 FROM payment_transaction WHERE id = %s FOR NO KEY UPDATE",
            [tx_sudo.id],
        )
        tx_sudo.invalidate_recordset(["state"])
        if tx_sudo.state != "draft":
            raise ValidationError(_("Cielo: This payment was already processed."))

        # The card details are only forwarded to Cielo: they never reach the
        # database.
        response_content = tx_sudo._cielo_create_sale(
            card_data=card_data, external_authentication=external_authentication
        )
        tx_sudo._handle_notification_data("cielo", {"response": response_content})

    @http.route(_3ds_route, type="json", auth="public")
    def cielo_3ds_params(self, reference, partner_id, access_token):
        """Return what the browser needs to authenticate a card with 3DS."""
        tx_sudo = self._get_checked_tx(reference, partner_id, access_token)
        if tx_sudo.state != "draft":
            raise ValidationError(_("Cielo: This payment was already processed."))
        return tx_sudo._cielo_get_3ds_params(request.httprequest.remote_addr)

    @http.route(
        _webhook_route, type="http", auth="public", methods=["POST"], csrf=False
    )
    def cielo_webhook(self):
        """Process the notification Cielo posts when a payment changes.

        The notification only carries the `PaymentId` and the `ChangeType`, and
        has no signature: the payment is queried on Cielo, so a forged
        notification can only make the server ask Cielo about a payment.
        """
        try:
            data = request.get_json_data()
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        _logger.info(
            "notification received from Cielo:\n%s",
            pprint.pformat(redact_payload(data)),
        )
        payment_id = data.get("PaymentId")
        if not payment_id:
            return request.make_response("missing PaymentId", status=400)
        if data.get("ChangeType") != const.NOTIFICATION_STATUS_CHANGE:
            return request.make_response("ignored")

        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search(
                [
                    ("provider_reference", "=", payment_id),
                    ("provider_code", "=", "cielo"),
                ],
                limit=1,
            )
        )
        if not tx_sudo:
            # The transaction may not be committed yet: Cielo tries again.
            _logger.warning("no transaction matches the Cielo payment %s", payment_id)
            return request.make_response("unknown payment", status=404)
        try:
            response_content = tx_sudo.provider_id._cielo_get_payment(payment_id)
            tx_sudo._handle_notification_data("cielo", {"response": response_content})
        except ValidationError:
            _logger.exception("unable to process the Cielo payment %s", payment_id)
            return request.make_response("error", status=500)
        return request.make_response("OK")
