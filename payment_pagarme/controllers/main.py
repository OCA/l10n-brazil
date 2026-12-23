# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import pprint

import requests
from werkzeug.exceptions import Forbidden

from odoo import _, http
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.payment import utils as payment_utils

from .. import const

_logger = logging.getLogger(__name__)


class PagarmeController(http.Controller):
    _webhook_url = "/payment/pagarme/webhook"

    def _get_transaction(self, reference, access_token):
        """The transaction of a payer's request, once the token proves the payer
        got the reference from us."""
        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search([("reference", "=", reference), ("provider_code", "=", "pagarme")])
        )
        if not tx_sudo or not payment_utils.check_access_token(
            access_token, reference, tx_sudo.partner_id.id
        ):
            raise ValidationError(_("Pagar.me: Received tampered payment data."))
        return tx_sudo

    @http.route("/payment/pagarme/tds_token", type="json", auth="public")
    def pagarme_tds_token(self, reference, access_token):
        """The token the 3DS library needs; it takes the secret key, so it is
        issued here and never in the browser."""
        tx_sudo = self._get_transaction(reference, access_token)
        provider = tx_sudo.provider_id
        if provider.pagarme_3ds == "off":
            raise ValidationError(_("Pagar.me: 3D Secure is not enabled."))
        url = f"{const.TDS_API_URL[provider._pagarme_get_environment()]}/tds-token"
        try:
            response = requests.get(
                url, auth=(provider.pagarme_secret_key or "", ""), timeout=30
            )
            response.raise_for_status()
            token = response.json()["tds_token"]
        except (requests.exceptions.RequestException, ValueError, KeyError):
            _logger.exception("Pagar.me did not issue a 3DS token")
            raise ValidationError(
                _("Pagar.me: The card authentication is unavailable.")
            ) from None
        return {"token": token}

    @http.route("/payment/pagarme/payment", type="json", auth="public")
    def pagarme_payment(self, reference, access_token, card_token, tds_result=None):
        """Charge the card of the token and process the answer.

        :param str card_token: The token the browser got with the public key.
        :param dict tds_result: What the 3DS library answered, if it ran.
        """
        tx_sudo = self._get_transaction(reference, access_token)
        # Lock the row: a second click must not charge the card twice.
        tx_sudo.env.cr.execute(
            "SELECT 1 FROM payment_transaction WHERE id = %s FOR NO KEY UPDATE",
            [tx_sudo.id],
        )
        if tx_sudo.state != "draft" or tx_sudo.pagarme_order_id:
            raise ValidationError(_("Pagar.me: This payment was already sent."))
        authentication = tx_sudo._pagarme_get_card_authentication(tds_result)
        tx_sudo._pagarme_create_order(card_token, authentication)
        return {"state": tx_sudo.state}

    @http.route(_webhook_url, type="http", methods=["POST"], auth="public", csrf=False)
    def pagarme_webhook(self):
        """Process a notification of Pagar.me.

        The documentation does not describe a signature, so the body is only a hint:
        the order it names is read back from the API with the secret key, and that
        answer is what changes the transaction.
        """
        try:
            event = request.get_json_data()
        except ValueError:
            raise Forbidden() from None
        if not isinstance(event, dict):
            raise Forbidden()
        _logger.info("Pagar.me webhook:\n%s", pprint.pformat(event.get("type")))
        if event.get("type") not in const.WEBHOOK_EVENTS:
            return request.make_json_response("")
        order_id = self._get_order_id(event)
        if not order_id:
            return request.make_json_response("")
        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search(
                [
                    ("provider_code", "=", "pagarme"),
                    ("pagarme_order_id", "=", order_id),
                    ("operation", "!=", "refund"),
                ],
                limit=1,
            )
        )
        if not tx_sudo:
            _logger.warning("Pagar.me webhook for an unknown order %s", order_id)
            return request.make_json_response("")
        try:
            tx_sudo._pagarme_refresh()
        except ValidationError:
            _logger.exception("Unable to process the Pagar.me webhook")
            return request.make_json_response("", status=500)
        return request.make_json_response("")

    @staticmethod
    def _get_order_id(event):
        """The order an event is about: the data itself for order events, the
        `order` of a charge, or of the charge a chargeback names."""
        data = event.get("data") or {}
        if not isinstance(data, dict):
            return None
        if str(event.get("type", "")).startswith("order.") and data.get("id"):
            return data["id"]
        order = data.get("order") or (data.get("charge") or {}).get("order") or {}
        if isinstance(order, dict) and order.get("id"):
            return order["id"]
        order_id = data.get("order_id")
        return order_id or (
            data["id"] if str(data.get("id", "")).startswith("or_") else None
        )
