# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import re
import unicodedata
from datetime import timedelta

import pytz

from odoo import _, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.l10n_br_payment_gateway.utils import detect_brand
from odoo.addons.payment import utils as payment_utils

from .. import const

_logger = logging.getLogger(__name__)

IPV4 = re.compile(r"^\d{1,3}(\.\d{1,3}){3}$")
DEFAULT_TIMEZONE = "America/Sao_Paulo"


def _first_data(response):
    """The block of the answer that carries the transaction: the query wraps it in
    `authorization` (card and approved Pix) or `qrCodeResponse` (Pix to pay)."""
    return response.get("authorization") or response.get("qrCodeResponse") or response


def _return_code(response):
    data = _first_data(response)
    return str(data.get("returnCode") or response.get("returnCode") or "")


def _return_message(response):
    data = _first_data(response)
    return data.get("returnMessage") or response.get("returnMessage") or ""


def _ascii_name(name):
    """The holder name as Rede takes it: no accents or special characters, 30 long."""
    text = unicodedata.normalize("NFKD", name or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^A-Za-z ]", "", text).strip()[:30]


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    rede_reference = fields.Char(
        string="Rede Order Code",
        readonly=True,
        copy=False,
        index=True,
        help="The order code sent to Rede (16 characters at most).",
    )

    # === BUSINESS METHODS - PAYMENT FLOW === #

    def _get_specific_processing_values(self, processing_values):
        """Override of `payment` to return the access token of the Rede routes."""
        res = super()._get_specific_processing_values(processing_values)
        if self.provider_code != "rede":
            return res
        return {
            "access_token": payment_utils.generate_access_token(
                processing_values["reference"], processing_values["partner_id"]
            )
        }

    def _rede_get_reference(self):
        """The order code of Rede: the prefix and the transaction id."""
        self.ensure_one()
        if not self.rede_reference:
            # The prefix has 6 characters at most and the id 10 digits: it fits the
            # 16 characters of Rede.
            prefix = self.provider_id.rede_reference_prefix or ""
            self.rede_reference = f"{prefix}{self.id}"
        return self.rede_reference

    def _rede_get_urls(self):
        """The addresses Rede sends the payer back to after the 3DS challenge.

        Rede takes 87 characters at most, so the routes are short."""
        self.ensure_one()
        base_url = self.provider_id.get_base_url()
        reference = self._rede_get_reference()
        return [
            {
                "kind": "threeDSecureSuccess",
                "url": f"{base_url}/payment/rede/ok/{reference}",
            },
            {
                "kind": "threeDSecureFailure",
                "url": f"{base_url}/payment/rede/fail/{reference}",
            },
            {
                "kind": "threeDSecureCallback",
                "url": f"{base_url}/payment/rede/cb/{reference}",
            },
        ]

    def _rede_get_three_d_secure_values(self, browser, ip_address, user_agent):
        """The `threeDSecure` block of the authorization, by the 3DS setting."""
        self.ensure_one()
        provider = self.provider_id
        browser = browser or {}
        payer = self._l10n_br_payment_payer_data()
        address = payer["address"]
        phone = payer["phone"]
        street = f"{address['street']}, {address['number']}".strip(", ")
        values = {
            "embedded": True,
            "onFailure": const.THREE_D_SECURE_ON_FAILURE[provider.rede_three_d_secure],
            "userAgent": (user_agent or "")[:255],
            "responseMode": "event",
            "device": {
                "colorDepth": int(browser.get("colorDepth") or 24),
                "deviceType3ds": "BROWSER",
                "javaEnabled": bool(browser.get("javaEnabled")),
                "language": str(browser.get("language") or "pt-BR")[:8],
                "screenHeight": int(browser.get("screenHeight") or 0),
                "screenWidth": int(browser.get("screenWidth") or 0),
                "timeZoneOffset": int(browser.get("timeZoneOffset", 3)),
            },
            "billing": {
                "address": street[:128],
                "city": address["city"][:64],
                "state": address["state"],
                "country": "Brasil",
                "emailAddress": payer["email"][:128],
                "phoneNumber": f"{phone['area_code']}{phone['number']}"[:32],
            },
        }
        # Rede refuses the whole payment (06, PostalCode invalid size) unless the zip
        # code is 00000-000: a zip code of another shape is left out.
        zip_code = address["zip"]
        if len(zip_code) == 8:
            values["billing"]["postalCode"] = f"{zip_code[:5]}-{zip_code[5:]}"
        if ip_address and IPV4.match(ip_address):
            values["ipAddress"] = ip_address
        return values

    def _rede_get_card_payload(
        self, card, browser=None, ip_address=None, user_agent=None
    ):
        """The body of the authorization request. The card is only read here."""
        self.ensure_one()
        provider = self.provider_id
        payload = {
            "capture": not provider.capture_manually,
            "kind": "credit",
            "reference": self._rede_get_reference(),
            "amount": self._l10n_br_payment_amount_cents(),
            "cardholderName": _ascii_name(card.get("holder")),
            "cardNumber": re.sub(r"\D", "", card.get("number") or ""),
            "expirationMonth": int(card.get("expMonth") or 0),
            "expirationYear": int(card.get("expYear") or 0),
            "securityCode": card.get("cvv") or "",
            "subscription": False,
            "origin": 1,
        }
        if self.installments > 1:
            payload["installments"] = self.installments
        if provider.rede_soft_descriptor:
            payload["softDescriptor"] = provider.rede_soft_descriptor
        if provider.rede_three_d_secure != "off":
            payload["threeDSecure"] = self._rede_get_three_d_secure_values(
                browser, ip_address, user_agent
            )
            payload["urls"] = self._rede_get_urls()
        return payload

    def _rede_check_can_send(self):
        self.ensure_one()
        self._ensure_provider_is_not_disabled()
        if self.state != "draft":
            raise ValidationError(_("Rede: This payment was already submitted."))
        if not 1 <= self.installments <= const.MAX_INSTALLMENTS:
            raise ValidationError(
                _(
                    "Rede: The number of installments must be between 1 and %s.",
                    const.MAX_INSTALLMENTS,
                )
            )

    def _rede_send_card_payment(
        self, card, browser=None, ip_address=None, user_agent=None
    ):
        """Send the card to Rede and process the answer.

        The card is in the body of the request and nowhere else: it is not stored and
        the logs hide it.

        :return: The address of the 3DS challenge when the payer must go there.
        :rtype: str or bool
        """
        self.ensure_one()
        self._rede_check_can_send()
        payload = self._rede_get_card_payload(card, browser, ip_address, user_agent)
        try:
            response = self.provider_id._rede_make_request("transactions", payload)
        except ValidationError:
            # The answer may have been lost: ask Rede what became of the order.
            response = self._rede_recover_response()
            if response is None:
                raise
        self._process_notification_data({"response": response})
        three_d_secure = response.get("threeDSecure") or {}
        if _return_code(response) == const.CODE_3DS_REDIRECT:
            return three_d_secure.get("url") or False
        return False

    def _rede_recover_response(self):
        """After a failure of the request, the answer of the query by order code, or
        None when Rede knows no such order or cannot be reached."""
        self.ensure_one()
        try:
            response = self.provider_id._rede_make_request(
                "transactions",
                method="GET",
                params={"reference": self._rede_get_reference()},
            )
        except ValidationError:
            return None
        if _return_code(response) in ("", const.CODE_NOT_FOUND):
            return None
        return response

    def _rede_send_pix(self):
        """Ask Rede for the Pix QR code of the transaction and record it."""
        self.ensure_one()
        self._rede_check_can_send()
        provider = self.provider_id
        timezone = pytz.timezone(DEFAULT_TIMEZONE)
        expiration = fields.Datetime.now().replace(tzinfo=pytz.utc).astimezone(
            timezone
        ) + timedelta(minutes=provider.rede_pix_expiration_minutes)
        payload = {
            "kind": "pix",
            "reference": self._rede_get_reference(),
            "amount": self._l10n_br_payment_amount_cents(),
            "qrCode": {"dateTimeExpiration": expiration.strftime("%Y-%m-%dT%H:%M:%S")},
        }
        response = provider._rede_make_request("transactions", payload)
        self._process_notification_data({"response": response})

    def _rede_sync(self):
        """Ask Rede for the state of the transaction and process the answer.

        The query is by the id of Rede when known, else by the order code (a payer
        that has not come back from the 3DS challenge has no id yet).

        :return: The answer of Rede.
        :rtype: dict
        """
        self.ensure_one()
        provider = self.provider_id
        if self.provider_reference:
            response = provider._rede_make_request(
                f"transactions/{self.provider_reference}", method="GET"
            )
        else:
            response = provider._rede_make_request(
                "transactions",
                method="GET",
                params={"reference": self._rede_get_reference()},
            )
        if _return_code(response) != const.CODE_NOT_FOUND:
            self._process_notification_data({"response": response})
        return response

    # === BUSINESS METHODS - NOTIFICATION PROCESSING === #

    def _get_tx_from_notification_data(self, provider_code, notification_data):
        """Override of `payment` to find the transaction by the order code or by the
        id of Rede."""
        tx = super()._get_tx_from_notification_data(provider_code, notification_data)
        if provider_code != "rede" or len(tx) == 1:
            return tx
        response = notification_data.get("response") or {}
        data = _first_data(response)
        reference = data.get("reference") or response.get("reference")
        tid = data.get("tid") or response.get("tid")
        domain = [("provider_code", "=", "rede"), ("operation", "!=", "refund")]
        tx = self.browse()
        if reference:
            tx = self.search([("rede_reference", "=", reference)] + domain, limit=1)
        if not tx and tid:
            tx = self.search([("provider_reference", "=", tid)] + domain, limit=1)
        if not tx:
            raise ValidationError(
                _("Rede: No transaction found matching the order code %s.", reference)
            )
        return tx

    def _process_notification_data(self, notification_data):
        """Override of `payment` to process the answer of Rede."""
        super()._process_notification_data(notification_data)
        if self.provider_code != "rede":
            return
        response = notification_data.get("response") or {}
        if self.payment_method_code == "pix":
            self._rede_process_pix(response)
        else:
            self._rede_process_card(response)

    def _rede_set_state(self, state, message=None):
        """Move the transaction to `state` unless it is already settled."""
        self.ensure_one()
        if self.state == state:
            return
        if self.state in ("done", "cancel", "error"):
            _logger.info(
                "Rede: transaction %s is %s, ignoring the move to %s",
                self.reference,
                self.state,
                state,
            )
            return
        setter = {
            "pending": self._set_pending,
            "authorized": self._set_authorized,
            "done": self._set_done,
            "cancel": self._set_canceled,
            "error": self._set_error,
        }[state]
        if message:
            setter(message)
        else:
            setter()

    def _rede_amount_matches(self, data):
        """Whether the amount Rede holds is what the payer was asked to pay."""
        self.ensure_one()
        amount = data.get("amount")
        if amount is None:
            return True
        if int(amount) == self._l10n_br_payment_amount_cents():
            return True
        self._rede_set_state(
            "error",
            _("Rede: The amount of the payment does not match the transaction."),
        )
        return False

    def _rede_find_brand(self, name):
        """The payment method of the card brand Rede names, if there is one."""
        key = re.sub(r"[^a-z0-9]", "", (name or "").lower())
        code = const.BRAND_CODES.get(key)
        if not code:
            return self.env["payment.method"]
        return (
            self.env["payment.method"]
            .with_context(active_test=False)
            .search(
                [("code", "=", code), ("primary_payment_method_id", "!=", False)],
                limit=1,
            )
        )

    def _rede_write_card_result(self, data):
        """Record what Rede returned about the card payment."""
        self.ensure_one()
        brand = data.get("brand") or {}
        values = {}
        if data.get("tid"):
            values["provider_reference"] = data["tid"]
        if data.get("nsu"):
            values["acquirer_reference"] = data["nsu"]
        authorization_code = data.get("authorizationCode") or brand.get(
            "authorizationCode"
        )
        if authorization_code:
            values["authorization_code"] = authorization_code
        brand_method = self._rede_find_brand(brand.get("name"))
        if not brand_method and data.get("cardBin"):
            # The live API answers without the brand object: work it out of the BIN.
            brand_method = self._rede_find_brand(detect_brand(data["cardBin"]))
        if brand_method:
            values["card_brand_id"] = brand_method.id
        installments = int(data.get("installments") or 0)
        if installments >= 1 and installments != self.installments:
            values["installments"] = installments
        if values:
            self.write(values)

    def _rede_process_card(self, response):
        """Update the transaction from an authorization, capture or query answer."""
        self.ensure_one()
        data = _first_data(response)
        code = _return_code(response)
        message = _return_message(response)
        if data.get("tid") and not self.provider_reference:
            self.provider_reference = data["tid"]
        if code == const.CODE_3DS_REDIRECT:
            self._rede_set_state("pending")
            return
        if code == const.CODE_NOT_FOUND:
            return
        if code != const.CODE_SUCCESS:
            _logger.info(
                "Rede declined transaction %s: %s %s", self.reference, code, message
            )
            self._rede_set_state(
                "error",
                _(
                    "Rede: The payment was declined (%(code)s: %(message)s).",
                    code=code,
                    message=message,
                ),
            )
            return
        status = (data.get("status") or "").lower()
        if not status:  # The answer to the authorization request carries no status.
            status = (
                const.STATUS_PENDING
                if self.provider_id.capture_manually
                else const.STATUS_APPROVED
            )
        if status == const.STATUS_DENIED:
            self._rede_set_state("error", message or _("Rede: payment denied."))
        elif status == const.STATUS_CANCELED:
            self._rede_set_state("cancel", _("Rede: The payment was canceled."))
        elif self._rede_amount_matches(data):
            self._rede_write_card_result(data)
            if status == const.STATUS_APPROVED:
                self._rede_set_state("done")
            elif self.provider_id.capture_manually:
                self._rede_set_state("authorized")
            else:
                self._rede_set_state("pending")

    def _rede_process_pix(self, response):
        """Update the transaction from a Pix QR code request or query answer."""
        self.ensure_one()
        data = _first_data(response)
        qr_code = response.get("qrCodeResponse") or {}
        code = _return_code(response)
        message = _return_message(response)
        tid = data.get("tid") or response.get("tid")
        if tid and not self.provider_reference:
            self.provider_reference = tid
        if code == const.CODE_NOT_FOUND:
            return
        if code == const.CODE_PIX_EXPIRED:
            self._rede_set_state("cancel", _("Rede: The Pix QR code expired."))
            return
        if code != const.CODE_SUCCESS:
            self._rede_set_state(
                "error",
                _(
                    "Rede: The Pix QR code was not issued (%(code)s: %(message)s).",
                    code=code,
                    message=message,
                ),
            )
            return
        status = (data.get("status") or "").lower()
        if status == const.STATUS_APPROVED:
            if self._rede_amount_matches(data):
                if data.get("txid"):
                    self.txid = data["txid"]
                self._rede_set_state("done")
        elif status == const.STATUS_CANCELED:
            self._rede_set_state("cancel", _("Rede: The Pix payment was canceled."))
        else:
            copy_paste = qr_code.get("qrCodeData") or data.get("qrCodeData")
            if copy_paste and not self.pix_copia_cola:
                self._l10n_br_set_pix(
                    copy_paste,
                    txid=tid,
                    expiration=qr_code.get("dateTimeExpiration")
                    or qr_code.get("expirationQrCode"),
                )
            self._rede_set_state("pending")

    # === BUSINESS METHODS - CAPTURE, VOID AND REFUND === #

    def _rede_check_response(self, response, codes=(const.CODE_SUCCESS,)):
        """Raise the message of Rede when the answer is not one of `codes`."""
        code = _return_code(response)
        if code not in codes:
            raise ValidationError(
                _(
                    "Rede: The request was refused (%(code)s: %(message)s).",
                    code=code,
                    message=_return_message(response),
                )
            )
        return code

    def _send_capture_request(self, amount_to_capture=None):
        """Override of `payment` to capture the authorization at Rede.

        Only the whole authorization is captured."""
        child_capture_tx = super()._send_capture_request(
            amount_to_capture=amount_to_capture
        )
        if self.provider_code != "rede":
            return child_capture_tx
        response = self.provider_id._rede_make_request(
            f"transactions/{self.provider_reference}",
            {"amount": self._l10n_br_payment_amount_cents()},
            method="PUT",
        )
        self._rede_check_response(response)
        self._set_done()
        return child_capture_tx

    def _send_void_request(self, amount_to_void=None):
        """Override of `payment` to cancel the whole authorization at Rede."""
        child_void_tx = super()._send_void_request(amount_to_void=amount_to_void)
        if self.provider_code != "rede":
            return child_void_tx
        response = self.provider_id._rede_make_request(
            f"transactions/{self.provider_reference}/refunds",
            {"amount": self._l10n_br_payment_amount_cents()},
        )
        self._rede_check_response(response, const.REFUND_CODES)
        self._set_canceled()
        return child_void_tx

    def _send_refund_request(self, amount_to_refund=None):
        """Override of `payment` to refund the payment at Rede.

        A full refund gives back what the payer paid, interest included."""
        refund_tx = super()._send_refund_request(amount_to_refund=amount_to_refund)
        if self.provider_code != "rede":
            return refund_tx
        amount = amount_to_refund or self.amount
        if self.currency_id.compare_amounts(amount, self.amount) == 0:
            amount = self.amount_charged
        response = self.provider_id._rede_make_request(
            f"transactions/{self.provider_reference}/refunds",
            {"amount": self._l10n_br_payment_amount_cents(amount)},
        )
        code = self._rede_check_response(response, const.REFUND_CODES)
        refund_tx.provider_reference = (
            response.get("refundId") or response.get("cancelId") or refund_tx.reference
        )
        if code == const.CODE_REFUND_DONE:
            refund_tx._set_done()
        else:  # Requested: Rede confirms it later (D+1 for most cards).
            refund_tx._set_pending()
        return refund_tx

    def _rede_sync_refund(self):
        """Settle a refund Rede was still processing, by the refunds of the source."""
        self.ensure_one()
        source = self.source_transaction_id
        response = self.provider_id._rede_make_request(
            f"transactions/{source.provider_reference}", method="GET"
        )
        refunds = response.get("refunds") or []
        if isinstance(refunds, dict):
            refunds = [refunds]
        for refund in refunds:
            if refund.get("refundId") != self.provider_reference:
                continue
            status = (refund.get("status") or "").lower()
            if status == const.REFUND_STATUS_DONE:
                self._rede_set_state("done")
            elif status == const.REFUND_STATUS_DENIED:
                self._rede_set_state("error", _("Rede: The refund was denied."))

    # === CRON === #

    def _cron_rede_sync_transactions(self):
        """Ask Rede about the payments that wait for an answer: Pix to be paid, card
        payers still at the 3DS challenge and refunds being processed."""
        since = fields.Datetime.now() - timedelta(days=const.CRON_LOOKBACK_DAYS)
        transactions = self.search(
            [
                ("provider_code", "=", "rede"),
                ("state", "=", "pending"),
                ("create_date", ">=", since),
            ]
        )
        for tx in transactions:
            try:
                with self.env.cr.savepoint():
                    tx._rede_sync_pending()
            except Exception:  # noqa: BLE001 - one failure must not stop the others
                _logger.exception("Rede: could not update transaction %s", tx.reference)

    def _rede_sync_pending(self):
        self.ensure_one()
        if self.operation == "refund":
            self._rede_sync_refund()
            return
        response = self._rede_sync()
        if (
            _return_code(response) == const.CODE_NOT_FOUND
            and self.state == "pending"
            and self.payment_method_code != "pix"
        ):
            limit = fields.Datetime.now() - timedelta(
                minutes=const.PENDING_3DS_TIMEOUT_MINUTES
            )
            if self.create_date < limit:
                self._rede_set_state(
                    "cancel", _("Rede: The card authentication was not completed.")
                )
