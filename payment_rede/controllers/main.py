# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging

from werkzeug.exceptions import Forbidden

from odoo import _, http
from odoo.exceptions import ValidationError
from odoo.http import Response, request
from odoo.tools import consteq

from odoo.addons.payment import utils as payment_utils

from .. import const

_logger = logging.getLogger(__name__)

CARD_KEYS = ("number", "holder", "expMonth", "expYear", "cvv")


class RedeController(http.Controller):
    _payment_url = "/payment/rede/payment"
    _success_url = "/payment/rede/ok/<string:reference>"
    _failure_url = "/payment/rede/fail/<string:reference>"
    _callback_url = "/payment/rede/cb/<string:reference>"
    _webhook_url = "/payment/rede/webhook"

    @http.route(_payment_url, type="json", auth="public")
    def rede_payment(
        self, reference, partner_id, access_token, card=None, browser=None
    ):
        """Send the payment to Rede: the card, or the request of a Pix QR code.

        :param str reference: The reference of the transaction.
        :param int partner_id: The partner making the payment.
        :param str access_token: Proves the values come from the processing values.
        :param dict card: number, holder, expMonth, expYear and cvv of the card.
        :param dict browser: The device data the 3DS authentication asks for.
        :return: The address of the 3DS challenge, if the payer must go there.
        :rtype: dict
        """
        if not payment_utils.check_access_token(access_token, reference, partner_id):
            raise ValidationError(_("Rede: Received tampered payment request data."))
        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search(
                [("reference", "=", reference), ("provider_code", "=", "rede")], limit=1
            )
        )
        if not tx_sudo:
            raise ValidationError(_("Rede: Transaction not found."))
        # Lock the row: two submissions of the same payment must not both go out.
        request.env.cr.execute(
            "SELECT 1 FROM payment_transaction WHERE id = %s FOR NO KEY UPDATE",
            [tx_sudo.id],
        )
        tx_sudo.invalidate_recordset()
        if tx_sudo.payment_method_code == "pix":
            tx_sudo._rede_send_pix()
            return {}
        if not card or not all(card.get(key) for key in CARD_KEYS):
            raise ValidationError(_("Rede: The card data is incomplete."))
        redirect_url = tx_sudo._rede_send_card_payment(
            card,
            browser=browser,
            ip_address=payment_utils.get_customer_ip_address(),
            user_agent=request.httprequest.user_agent.string,
        )
        return {"redirect_url": redirect_url}

    def _get_tx_by_reference(self, reference):
        return (
            request.env["payment.transaction"]
            .sudo()
            .search(
                [("rede_reference", "=", reference), ("provider_code", "=", "rede")],
                limit=1,
            )
        )

    def _sync(self, tx_sudo):
        """Ask Rede for the state of the transaction (the notifications carry no
        proof: the answer of the API is what counts)."""
        try:
            tx_sudo._rede_sync()
        except ValidationError:
            _logger.warning("Rede: could not update %s", tx_sudo.reference)

    @http.route(
        _success_url,
        type="http",
        auth="public",
        methods=["GET", "POST"],
        csrf=False,
    )
    def rede_3ds_success(self, reference, **_kwargs):
        """The payer comes back from the 3DS challenge."""
        tx_sudo = self._get_tx_by_reference(reference)
        if tx_sudo:
            self._sync(tx_sudo)
        return request.redirect("/payment/status")

    @http.route(
        _failure_url,
        type="http",
        auth="public",
        methods=["GET", "POST"],
        csrf=False,
    )
    def rede_3ds_failure(self, reference, **_kwargs):
        """The payer comes back from a 3DS challenge that failed."""
        tx_sudo = self._get_tx_by_reference(reference)
        if tx_sudo:
            self._sync(tx_sudo)
            if tx_sudo.state == "pending":
                tx_sudo._set_error(_("Rede: The authentication of the card failed."))
        return request.redirect("/payment/status")

    @http.route(_callback_url, type="http", auth="public", methods=["POST"], csrf=False)
    def rede_3ds_callback(self, reference, **_kwargs):
        """Rede tells the result of the 3DS authentication."""
        tx_sudo = self._get_tx_by_reference(reference)
        if tx_sudo:
            self._sync(tx_sudo)
        return Response("[accepted]", status=200)

    @http.route(_webhook_url, type="http", auth="public", methods=["POST"], csrf=False)
    def rede_webhook(self):
        """Pix notifications: the body carries only the id of the transaction, so
        the state comes from the query to Rede, and repeating one does no harm."""
        try:
            data = request.get_json_data()
        except ValueError:
            return Response("Bad Request", status=400)
        events = data.get("events") or []
        tid = (data.get("data") or {}).get("id")
        _logger.info("Rede webhook: events %s, transaction %s", events, tid)
        if const.WEBHOOK_EVENT_PIX in events and tid:
            tx_sudo = (
                request.env["payment.transaction"]
                .sudo()
                .search(
                    [
                        ("provider_code", "=", "rede"),
                        ("provider_reference", "=", tid),
                        ("operation", "!=", "refund"),
                    ],
                    limit=1,
                )
            )
            if tx_sudo:
                self._check_webhook_token(tx_sudo)
                self._sync(tx_sudo)
            else:
                _logger.info("Rede webhook: no transaction %s", tid)
        elif const.WEBHOOK_EVENT_PIX_REFUND in events:
            _logger.info("Rede webhook: Pix refund made outside Odoo, nothing to do")
        return Response("[accepted]", status=200)

    @staticmethod
    def _check_webhook_token(tx_sudo):
        """When the provider has a token, the notification must carry it."""
        expected = tx_sudo.provider_id.rede_webhook_token
        if not expected:
            return
        received = request.httprequest.headers.get("Authorization", "")
        if not consteq(received, expected):
            _logger.warning("Rede webhook: invalid token")
            raise Forbidden()
