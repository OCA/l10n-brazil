# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import json
import logging
import pprint

from werkzeug.exceptions import NotFound
from werkzeug.urls import url_encode

from odoo import _, http
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.payment import utils as payment_utils

from ..utils import GetnetApiError, redact_getnet

_logger = logging.getLogger(__name__)


class GetnetController(http.Controller):
    _payment_url = "/payment/getnet/payment"
    _webhook_url = "/payment/getnet/webhook"
    _challenge_url = "/payment/getnet/3ds/challenge"

    @http.route(_payment_url, type="json", auth="public")
    def getnet_payment(
        self,
        reference,
        converted_amount,
        currency_id,
        partner_id,
        access_token,
        card=None,
        authentication=None,
    ):
        """Issue the payment of a transaction: authorize the card, or issue the
        Pix charge or the boleto.

        :param str reference: The reference of the transaction.
        :param int converted_amount: The amount charged, in cents.
        :param int currency_id: The currency of the transaction.
        :param int partner_id: The payer, as a `res.partner` id.
        :param str access_token: Seals the values above.
        :param dict card: number, holder, exp_month, exp_year, cvv, brand.
        :param dict authentication: The result of the 3DS authentication.
        :return: `challenge_url` when the payer must authenticate the card.
        :rtype: dict
        """
        if not payment_utils.check_access_token(
            access_token, reference, converted_amount, currency_id, partner_id
        ):
            raise ValidationError(_("Getnet: received tampered payment request."))
        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search([("reference", "=", reference), ("provider_code", "=", "getnet")])
        )
        if not tx_sudo or converted_amount != tx_sudo._l10n_br_payment_amount_cents():
            raise ValidationError(_("Getnet: received tampered payment request."))
        challenge = tx_sudo._getnet_process_payment(
            card=card, authentication=authentication
        )
        if not challenge:
            return {}
        query = url_encode(
            {
                "reference": reference,
                "access_token": payment_utils.generate_access_token(
                    reference, "getnet_challenge"
                ),
            }
        )
        return {"challenge_url": f"{self._challenge_url}?{query}"}

    @http.route(_challenge_url, type="http", auth="public", methods=["GET"])
    def getnet_challenge(self, reference=None, access_token=None, **_kwargs):
        """Serve the 3DS challenge page of Getnet. It needs the credentials of
        the merchant, so the server fetches it for the payer; the page runs in a
        sandbox, with no access to this site."""
        if not reference or not payment_utils.check_access_token(
            access_token, reference, "getnet_challenge"
        ):
            raise NotFound()
        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search([("reference", "=", reference), ("provider_code", "=", "getnet")])
        )
        href = tx_sudo.getnet_challenge_url
        if not href:
            raise NotFound()
        provider = tx_sudo.provider_id
        base_url = provider._getnet_get_base_url()
        if href.startswith(base_url):
            href = href[len(base_url) :]
        if not href.startswith("/"):
            raise NotFound()
        try:
            page = provider._getnet_make_request(
                href, method="GET", headers={"Accept": "text/html"}, raw=True
            )
        except GetnetApiError:
            raise NotFound() from None
        return request.make_response(
            page.content,
            headers=[
                ("Content-Type", "text/html; charset=utf-8"),
                (
                    "Content-Security-Policy",
                    "sandbox allow-forms allow-scripts allow-top-navigation "
                    "allow-popups",
                ),
            ],
        )

    @http.route(_webhook_url, type="http", auth="public", methods=["POST"], csrf=False)
    def getnet_webhook(self, **post):
        """Process a notification of Getnet.

        The notification carries no signature: it is accepted for a seller id of
        a provider and a payment of that provider with the same amount, and the
        provider can also ask Getnet for the payment before believing it.
        """
        data = self._getnet_read_notification(post)
        _logger.info(
            "Getnet: notification received\n%s", pprint.pformat(redact_getnet(data))
        )
        payment_id = data.get("payment_id") or data.get("id")
        providers = (
            request.env["payment.provider"]
            .sudo()
            .search(
                [
                    ("code", "=", "getnet"),
                    ("state", "!=", "disabled"),
                    ("getnet_seller_id", "=", data.get("seller_id") or False),
                ]
            )
        )
        if not providers:
            return self._getnet_answer(403, "Forbidden.")
        Transaction = request.env["payment.transaction"].sudo()
        try:
            tx_sudo = Transaction._get_tx_from_notification_data(
                "getnet",
                {"reference": data.get("order_id"), "payment_id": payment_id},
            )
        except ValidationError:
            return self._getnet_answer(412, "Not available.")
        if tx_sudo.provider_id not in providers or (
            payment_id
            and tx_sudo.provider_reference
            and payment_id != tx_sudo.provider_reference
        ):
            return self._getnet_answer(412, "Not available.")
        amount = data.get("amount")
        if amount is not None and str(amount) != str(
            tx_sudo._l10n_br_payment_amount_cents()
        ):
            _logger.warning(
                "Getnet: notification of %s with another amount", tx_sudo.reference
            )
            return self._getnet_answer(412, "Not available.")
        try:
            if tx_sudo.provider_id.getnet_confirm_notifications:
                tx_sudo._getnet_sync_from_gateway()
            else:
                tx_sudo._handle_notification_data(
                    "getnet",
                    {
                        "reference": tx_sudo.reference,
                        "payment_type": tx_sudo._getnet_kind(),
                        "payment_id": payment_id,
                        "status": str(data.get("status") or "").upper(),
                        "amount": None,
                        "response": data,
                    },
                )
        except GetnetApiError:
            # Getnet could not confirm the payment: ask it to try again.
            return self._getnet_answer(503, "Internal error.")
        return self._getnet_answer(200, "Received.")

    @staticmethod
    def _getnet_read_notification(post):
        """The notification, from the JSON body or from the parameters."""
        data = dict(post)
        try:
            body = json.loads(request.httprequest.get_data(as_text=True) or "{}")
        except ValueError:
            body = {}
        if isinstance(body, dict):
            data.update(body)
        return data

    @staticmethod
    def _getnet_answer(status, message):
        return request.make_json_response({"message": message}, status=status)
