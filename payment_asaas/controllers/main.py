# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import hmac
import logging
import pprint

from werkzeug.exceptions import Forbidden

from odoo import _, http
from odoo.exceptions import ValidationError
from odoo.http import request

from odoo.addons.payment import utils as payment_utils

from ..utils import redact_for_log

_logger = logging.getLogger(__name__)


class AsaasController(http.Controller):
    _pay_url = "/payment/asaas/pay"
    _return_url = "/payment/asaas/return"
    _webhook_url = "/payment/asaas/webhook"

    @http.route(_pay_url, type="json", auth="public")
    def asaas_pay(
        self,
        reference,
        converted_amount,
        currency_id,
        partner_id,
        access_token,
        card,
        device_info=None,
    ):
        """Charge the card of the payer for a transaction created in the form.

        :param str reference: The reference of the transaction.
        :param int converted_amount: The amount charged, in cents.
        :param int currency_id: The currency, as a `res.currency` id.
        :param int partner_id: The payer, as a `res.partner` id.
        :param str access_token: The token that proves the values were not changed.
        :param dict card: number, holder, expMonth, expYear and cvv.
        :param dict device_info: What the browser reports, for 3D Secure.
        :return: The challenge URL, if the payer must authenticate, or the error.
        :rtype: dict
        """
        if not payment_utils.check_access_token(
            access_token, reference, converted_amount, currency_id, partner_id
        ):
            raise ValidationError(_("Asaas: Received tampered payment request data."))
        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search(
                [("reference", "=", reference), ("provider_code", "=", "asaas")],
                limit=1,
            )
        )
        if (
            not tx_sudo
            or tx_sudo.currency_id.id != currency_id
            or tx_sudo.partner_id.id != partner_id
            or tx_sudo._l10n_br_payment_amount_cents() != converted_amount
        ):
            raise ValidationError(
                _("Asaas: No transaction found matching reference %s.", reference)
            )
        return tx_sudo._asaas_send_card_payment(
            card, device_info, payment_utils.get_customer_ip_address()
        )

    @http.route(
        f"{_return_url}/<path:reference>", type="http", methods=["GET"], auth="public"
    )
    def asaas_return(self, reference, **_kwargs):
        """The payer comes back from the 3D Secure challenge of the issuing bank.

        The return carries nothing, so Asaas is asked for the payment. The final
        word is the webhook, and the status page shows what is known meanwhile.
        """
        tx_sudo = (
            request.env["payment.transaction"]
            .sudo()
            .search(
                [("reference", "=", reference), ("provider_code", "=", "asaas")],
                limit=1,
            )
        )
        if tx_sudo.provider_reference and tx_sudo.state in ("draft", "pending"):
            try:
                tx_sudo._asaas_fetch_payment()
            except ValidationError:
                _logger.warning(
                    "Unable to fetch the Asaas payment of transaction %s", reference
                )
        return request.redirect("/payment/status")

    @http.route(_webhook_url, type="http", methods=["POST"], auth="public", csrf=False)
    def asaas_webhook(self, **_kwargs):
        """Process a notification of Asaas, authenticated by the webhook token.

        Notifications are acknowledged even when nothing matches them: after 15
        consecutive failures Asaas pauses the webhook queue.
        """
        provider_sudo = self._asaas_get_provider_by_token(
            request.httprequest.headers.get("asaas-access-token")
        )
        if not provider_sudo:
            _logger.warning("Asaas notification refused: invalid webhook token")
            raise Forbidden()
        data = request.get_json_data()
        _logger.info(
            "Notification received from Asaas:\n%s",
            pprint.pformat(redact_for_log(data)),
        )
        try:
            request.env["payment.transaction"].sudo()._handle_notification_data(
                "asaas", {**data, "provider_id": provider_sudo.id}
            )
        except ValidationError:
            _logger.exception("Unable to handle the Asaas notification; acknowledging")
        return ""

    @staticmethod
    def _asaas_get_provider_by_token(token):
        if not token:
            return request.env["payment.provider"]
        providers = (
            request.env["payment.provider"]
            .sudo()
            .search([("code", "=", "asaas"), ("state", "!=", "disabled")])
        )
        for provider in providers:
            expected = provider.asaas_webhook_token
            if expected and hmac.compare_digest(
                expected.encode(), token.encode("utf-8", "ignore")
            ):
                return provider
        return request.env["payment.provider"]
