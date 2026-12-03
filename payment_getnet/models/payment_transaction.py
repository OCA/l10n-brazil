# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import re
from datetime import datetime, time, timedelta

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.payment import utils as payment_utils

from .. import const
from ..utils import GetnetApiError, error_message

_logger = logging.getLogger(__name__)


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    getnet_challenge_url = fields.Char(
        string="3DS Challenge",
        readonly=True,
        copy=False,
        help="Address where Getnet asks the payer to authenticate the card.",
    )

    # === BUSINESS METHODS: PROCESSING VALUES === #

    def _get_specific_processing_values(self, processing_values):
        """Override of `payment` to return the values the browser sends back,
        sealed by an access token so the amount cannot be altered."""
        res = super()._get_specific_processing_values(processing_values)
        if self.provider_code != "getnet":
            return res
        converted_amount = self._l10n_br_payment_amount_cents()
        return {
            "converted_amount": converted_amount,
            "access_token": payment_utils.generate_access_token(
                processing_values["reference"],
                converted_amount,
                self.currency_id.id,
                processing_values["partner_id"],
            ),
        }

    # === BUSINESS METHODS: REQUESTS === #

    def _getnet_method_code(self):
        """`card`, `pix` or `boleto`, whatever brand the payer picked."""
        self.ensure_one()
        method = self.payment_method_id.primary_payment_method_id
        return (method or self.payment_method_id).code

    def _getnet_customer_id(self):
        self.ensure_one()
        return str(self.partner_id.commercial_partner_id.id)

    def _getnet_order_values(self):
        self.ensure_one()
        return {"order_id": self.reference, "sales_tax": 0, "product_type": "service"}

    def _getnet_customer_values(self):
        """The payer, as the credit and boleto requests ask for it."""
        self.ensure_one()
        payer = self._l10n_br_payment_payer_data()
        first_name, _sep, last_name = (payer["name"] or "").strip().partition(" ")
        phone = payer["phone"]
        address = payer["address"]
        country = address["country"]
        billing_address = {
            "street": address["street"],
            "number": address["number"],
            "complement": address["complement"],
            "district": address["district"],
            "city": address["city"],
            "state": address["state"],
            "country": "Brasil" if country == "BR" else country,
            "postal_code": address["zip"],
        }
        values = {
            "customer_id": self._getnet_customer_id(),
            "first_name": first_name,
            "last_name": last_name or first_name,
            "name": payer["name"],
            "document_type": payer["document_type"],
            "document_number": payer["document"],
            "email": payer["email"],
            "billing_address": {k: v for k, v in billing_address.items() if v},
        }
        if phone["number"]:
            values["phone_number"] = (
                f"{phone['country_code']}{phone['area_code']}{phone['number']}"
            )
        return values

    def _getnet_transaction_type(self):
        """Who finances the installments: the issuer when the payer pays the
        interest and the company did not take it, the company otherwise."""
        self.ensure_one()
        if self.installments <= 1:
            return const.TYPE_FULL
        issuer_interest = self.installment_interest_bearer == "customer" and (
            self.installment_interest_charged_by in (False, "provider")
        )
        return const.TYPE_WITH_INTEREST if issuer_interest else const.TYPE_NO_INTEREST

    @api.model
    def _getnet_authentication_values(self, authentication):
        """The result of the 3DS authentication done in the browser, in the
        names of the 3DS Getnet manual (field names of the credit request not
        validated in the sandbox). Nothing when the authentication did not
        succeed: the issuer then decides alone."""
        authentication = authentication or {}
        eci = str(authentication.get("eci") or "")
        if eci not in const.AUTHENTICATED_ECI:
            return {}
        values = {"eci": eci}
        for key in ("ucaf", "xid", "tdsver", "tdsdsxid"):
            if authentication.get(key):
                values[key] = authentication[key]
        return values

    def _getnet_prepare_credit_payload(self, number_token, card, authentication=None):
        self.ensure_one()
        provider = self.provider_id
        month = re.sub(r"\D", "", str(card.get("exp_month") or ""))
        year = re.sub(r"\D", "", str(card.get("exp_year") or ""))[-2:]
        authenticated = self._getnet_authentication_values(authentication)
        credit = {
            "delayed": bool(provider.capture_manually),
            "authenticated": bool(authenticated),
            "pre_authorization": False,
            "save_card_data": False,
            "transaction_type": self._getnet_transaction_type(),
            "number_installments": self.installments,
            "card": {
                "number_token": number_token,
                "cardholder_name": card.get("holder") or "",
                "security_code": card.get("cvv") or "",
                "brand": card.get("brand") or "",
                "expiration_month": month.zfill(2),
                "expiration_year": year,
            },
        }
        if authenticated:
            credit["authentication"] = authenticated
        if provider.getnet_soft_descriptor:
            credit["soft_descriptor"] = provider.getnet_soft_descriptor
        payload = {
            "seller_id": provider.getnet_seller_id,
            "amount": self._l10n_br_payment_amount_cents(),
            "currency": "BRL",
            "order": self._getnet_order_values(),
            "customer": self._getnet_customer_values(),
            "credit": credit,
        }
        ip_address = payment_utils.get_customer_ip_address()
        if ip_address:
            payload["device"] = {"ip_address": ip_address}
        return payload

    def _getnet_authorize_credit(self, card, authentication=None):
        """Tokenize the card and authorize the payment: the number leaves this
        method only inside the tokenization request."""
        self.ensure_one()
        card = card or {}
        number = re.sub(r"\D", "", str(card.get("number") or ""))
        if not number or not card.get("cvv") or not card.get("exp_month"):
            raise ValidationError(_("Getnet: the card data is incomplete."))
        provider = self.provider_id
        number_token = provider._getnet_tokenize(number, self._getnet_customer_id())
        payload = self._getnet_prepare_credit_payload(
            number_token, card, authentication
        )
        response = provider._getnet_make_request(const.CREDIT_PATH, payload=payload)
        return self._getnet_notification_data(response, "credit")

    def _getnet_prepare_boleto_payload(self):
        self.ensure_one()
        provider = self.provider_id
        due_date = self.due_date or (
            fields.Date.context_today(self)
            + timedelta(days=provider.getnet_boleto_days)
        )
        document_number = re.sub(r"\D", "", self.reference or "")[-15:] or str(self.id)
        return {
            "seller_id": provider.getnet_seller_id,
            "amount": self._l10n_br_payment_amount_cents(),
            "currency": "BRL",
            "order": self._getnet_order_values(),
            "boleto": {
                "our_number": None,
                "document_number": document_number,
                "expiration_date": due_date.strftime("%d/%m/%Y"),
                "instructions": self.boleto_instructions or "",
                "provider": "santander",
            },
            "customer": self._getnet_customer_values(),
        }

    def _getnet_issue_boleto(self):
        self.ensure_one()
        response = self.provider_id._getnet_make_request(
            const.BOLETO_PATH, payload=self._getnet_prepare_boleto_payload()
        )
        data = self._getnet_notification_data(response, "boleto")
        data["pdf"] = self._getnet_fetch_boleto_pdf(response)
        return data

    def _getnet_fetch_boleto_pdf(self, response):
        """The PDF of the boleto, when Getnet links it; its absence does not
        stop the boleto, the digitable line is enough to pay it."""
        self.ensure_one()
        links = (response.get("boleto") or {}).get("_links") or []
        href = next(
            (link.get("href") for link in links if link.get("rel") == "boleto_pdf"),
            None,
        )
        if not href:
            return False
        try:
            pdf_response = self.provider_id._getnet_make_request(
                href, method="GET", headers={"Accept": "application/pdf"}, raw=True
            )
        except GetnetApiError:
            return False
        content = pdf_response.content
        return content if content and content.startswith(b"%PDF") else False

    def _getnet_pix_expiration_seconds(self):
        """Seconds the QR code stays valid: until the end of the due date of an
        installment, the validity of the provider otherwise."""
        self.ensure_one()
        if self.due_date:
            end = datetime.combine(self.due_date, time.max)
            seconds = int((end - fields.Datetime.now()).total_seconds())
            return max(seconds, 60)
        return max(self.provider_id.getnet_pix_expiration, 1) * 60

    def _getnet_issue_pix(self):
        self.ensure_one()
        provider = self.provider_id
        payload = {
            "amount": self._l10n_br_payment_amount_cents(),
            "currency": "BRL",
            "order_id": self.reference,
            "customer_id": self._getnet_customer_id(),
        }
        response = provider._getnet_make_request(
            const.PIX_PATH,
            payload=payload,
            headers={
                "x-qrcode-expiration-time": str(self._getnet_pix_expiration_seconds())
            },
        )
        return self._getnet_notification_data(response, "pix")

    def _getnet_notification_data(self, response, payment_type):
        """What `_process_notification_data` reads, from an answer of Getnet."""
        self.ensure_one()
        return {
            "reference": self.reference,
            "payment_type": payment_type,
            "payment_id": response.get("payment_id"),
            "status": str(response.get("status") or "").upper(),
            "amount": response.get("amount"),
            "challenge_url": self._getnet_find_challenge_url(response),
            "response": response,
        }

    def _getnet_error_notification_data(self, error, payment_type):
        """A refusal of Getnet as notification data, keeping the payment id and
        the authorization data that come with a denied payment."""
        self.ensure_one()
        payload = error.payload if isinstance(error.payload, dict) else {}
        details = (payload.get("details") or [{}])[0]
        if not isinstance(details, dict):
            details = {}
        return {
            "reference": self.reference,
            "payment_type": payment_type,
            "payment_id": details.get("payment_id") or payload.get("payment_id"),
            "status": "ERROR",
            "message": error_message(payload) or str(error.args[0]),
            "response": {
                "credit": {
                    key: details[key]
                    for key in (
                        "authorization_code",
                        "terminal_nsu",
                        "acquirer_transaction_id",
                    )
                    if details.get(key)
                }
            },
        }

    @api.model
    def _getnet_find_challenge_url(self, response):
        """Link of the 3DS challenge, when Getnet asks the payer for one."""
        links = []
        for container in (
            response,
            response.get("additional_data") or {},
            response.get("credit") or {},
        ):
            links += container.get("_links") or []
        for link in links:
            if "3ds" in str(link.get("rel") or "").lower() and link.get("href"):
                return link["href"]
        return False

    def _getnet_process_payment(self, card=None, authentication=None):
        """Issue the payment of a transaction of the checkout: the card
        authorization, the Pix charge or the boleto. Idempotent.

        :return: The 3DS challenge address to send the payer to, or False.
        """
        self.ensure_one()
        if self.state != "draft" or self.provider_reference:
            return self.getnet_challenge_url
        method = self._getnet_method_code()
        try:
            if method == "pix":
                data = self._getnet_issue_pix()
            elif method == "boleto":
                data = self._getnet_issue_boleto()
            else:
                data = self._getnet_authorize_credit(card, authentication)
        except GetnetApiError as error:
            data = self._getnet_error_notification_data(error, self._getnet_kind())
        except ValidationError as error:
            self._set_error(str(error.args[0]))
            return False
        self._handle_notification_data("getnet", data)
        return self.getnet_challenge_url

    def _getnet_register(self):
        """Issue the charge of an installment of an invoice: boleto or Pix."""
        self.ensure_one()
        method = self._getnet_method_code()
        try:
            if method == "pix":
                data = self._getnet_issue_pix()
            else:
                data = self._getnet_issue_boleto()
        except GetnetApiError as error:
            raise UserError(
                _("Getnet could not issue the charge: %s", error.args[0])
            ) from error
        self._handle_notification_data("getnet", data)

    def _getnet_sync_from_gateway(self):
        """Ask Getnet for the payment and apply its answer."""
        self.ensure_one()
        body = self.provider_id._getnet_fetch_payment(self.provider_reference)
        body.setdefault("payment_id", self.provider_reference)
        data = self._getnet_notification_data(body, self._getnet_kind())
        data["reference"] = self.reference
        self._handle_notification_data("getnet", data)

    def _getnet_kind(self):
        method = self._getnet_method_code()
        return method if method in ("pix", "boleto") else "credit"

    @api.model
    def _cron_getnet_sync_pending(self):
        """Without a signed notification, ask Getnet for the open payments."""
        limit = fields.Datetime.now() - timedelta(days=45)
        pending = self.search(
            [
                ("provider_code", "=", "getnet"),
                ("state", "in", ("pending", "authorized")),
                ("operation", "!=", "refund"),
                ("provider_reference", "!=", False),
                ("create_date", ">", limit),
            ],
            limit=200,
        )
        for tx in pending:
            try:
                with self.env.cr.savepoint():
                    tx._getnet_sync_from_gateway()
            except (GetnetApiError, ValidationError) as error:
                _logger.warning("Getnet: could not sync %s: %s", tx.reference, error)

    # === BUSINESS METHODS: OPERATIONS === #

    def _send_refund_request(self, amount_to_refund=None):
        """Override of `payment` to cancel the card payment at Getnet."""
        refund_tx = super()._send_refund_request(amount_to_refund=amount_to_refund)
        if self.provider_code != "getnet":
            return refund_tx
        if self._getnet_method_code() in ("pix", "boleto"):
            raise UserError(_("Getnet: only card payments can be refunded here."))
        response = self.provider_id._getnet_make_request(
            const.CREDIT_CANCEL_PATH.format(self.provider_reference)
        )
        refund_tx._handle_notification_data(
            "getnet", refund_tx._getnet_notification_data(response, "credit")
        )
        return refund_tx

    def _send_capture_request(self, amount_to_capture=None):
        """Override of `payment` to confirm the authorization at Getnet."""
        child_capture_tx = super()._send_capture_request(
            amount_to_capture=amount_to_capture
        )
        if self.provider_code != "getnet":
            return child_capture_tx
        tx = child_capture_tx or self
        response = self.provider_id._getnet_make_request(
            const.CREDIT_CONFIRM_PATH.format(self.provider_reference)
        )
        data = tx._getnet_notification_data(response, "credit")
        data["manual_capture"] = True
        tx._handle_notification_data("getnet", data)
        return child_capture_tx

    def _send_void_request(self, amount_to_void=None):
        """Override of `payment` to cancel the authorization at Getnet."""
        child_void_tx = super()._send_void_request(amount_to_void=amount_to_void)
        if self.provider_code != "getnet":
            return child_void_tx
        tx = child_void_tx or self
        response = self.provider_id._getnet_make_request(
            const.CREDIT_CANCEL_PATH.format(self.provider_reference)
        )
        tx._handle_notification_data(
            "getnet", tx._getnet_notification_data(response, "credit")
        )
        return child_void_tx

    # === BUSINESS METHODS: NOTIFICATIONS === #

    @api.model
    def _get_tx_from_notification_data(self, provider_code, notification_data):
        """Override of `payment` to find the transaction by reference or by the
        payment id of Getnet."""
        tx = super()._get_tx_from_notification_data(provider_code, notification_data)
        if provider_code != "getnet" or len(tx) == 1:
            return tx
        reference = notification_data.get("reference")
        payment_id = notification_data.get("payment_id")
        if reference:
            tx = self.search(
                [("reference", "=", reference), ("provider_code", "=", "getnet")]
            )
        if not tx and payment_id:
            tx = self.search(
                [
                    ("provider_reference", "=", payment_id),
                    ("provider_code", "=", "getnet"),
                    ("operation", "!=", "refund"),
                ],
                limit=1,
            )
        if not tx:
            raise ValidationError(
                _(
                    "Getnet: no transaction found matching reference %(reference)s "
                    "or payment %(payment)s.",
                    reference=reference,
                    payment=payment_id,
                )
            )
        return tx

    def _process_notification_data(self, notification_data):
        """Override of `payment` to process the transaction from the answer or
        the notification of Getnet."""
        super()._process_notification_data(notification_data)
        if self.provider_code != "getnet":
            return
        response = notification_data.get("response") or {}
        payment_id = notification_data.get("payment_id")
        if payment_id and not self.provider_reference:
            self.provider_reference = payment_id
        status = str(notification_data.get("status") or "").upper()
        if self.operation != "refund":
            payment_type = notification_data.get("payment_type")
            if payment_type == "credit":
                self._getnet_apply_credit(response, notification_data)
            elif payment_type == "boleto":
                self._getnet_apply_boleto(response, notification_data.get("pdf"))
            elif payment_type == "pix":
                self._getnet_apply_pix(response)
            if status in const.PENDING_STATUSES and notification_data.get(
                "challenge_url"
            ):
                self.getnet_challenge_url = notification_data["challenge_url"]
        self._getnet_set_state(status, notification_data)

    def _getnet_set_state(self, status, notification_data):
        """Move the transaction to the state of the status of Getnet."""
        if status in const.DONE_STATUSES or (
            status in const.AUTHORIZED_STATUSES
            and (
                not self.provider_id.capture_manually
                or notification_data.get("manual_capture")
            )
        ):
            self._getnet_finish("done", None)
        elif status in const.AUTHORIZED_STATUSES:
            self._getnet_finish("authorized", None)
        elif status in const.PENDING_STATUSES:
            self._getnet_finish("pending", None)
        elif status in const.CANCEL_STATUSES:
            # The cancellation of a refund is the refund done.
            self._getnet_finish(
                "done" if self.operation == "refund" else "cancel", None
            )
        elif status in const.ERROR_STATUSES:
            message = notification_data.get("message") or _(
                "Getnet refused the payment (status %s).", status
            )
            self._getnet_finish("error", message)
        else:
            _logger.warning(
                "Getnet: unknown status %r for transaction %s", status, self.reference
            )

    def _getnet_finish(self, state, message):
        """Apply a state once: a notification repeated changes nothing."""
        if self.state == state:
            return
        if state == "done":
            self._set_done()
            if self.operation == "refund":
                self.env.ref("payment.cron_post_process_payment_tx")._trigger()
        elif state == "authorized":
            self._set_authorized()
        elif state == "pending":
            self._set_pending()
        elif state == "cancel":
            self._set_canceled()
        else:
            self._set_error(message)

    def _getnet_apply_credit(self, response, notification_data):
        """Record what the acquirer says of the card payment."""
        self.ensure_one()
        credit = response.get("credit") or {}
        values = {}
        if credit.get("authorization_code"):
            values["authorization_code"] = credit["authorization_code"]
        nsu = credit.get("terminal_nsu") or credit.get("acquirer_transaction_id")
        if nsu:
            values["acquirer_reference"] = nsu
        brand = self._getnet_find_brand(credit.get("brand"))
        if brand:
            values["card_brand_id"] = brand.id
        if (
            self.installments > 1
            and self._getnet_transaction_type() == const.TYPE_WITH_INTEREST
        ):
            values["installment_interest_charged_by"] = "provider"
        amount = notification_data.get("amount")
        if isinstance(amount, int | float) and amount:
            charged = self.currency_id.round(amount / 100)
            if self.currency_id.compare_amounts(charged, self.amount_charged):
                values["amount_charged"] = charged
        if values:
            self.write(values)

    def _getnet_find_brand(self, brand_name):
        """The `payment.method` of the brand that Getnet reports."""
        key = re.sub(r"[^a-z]", "", str(brand_name or "").lower())
        code = const.BRAND_CODES.get(key)
        if not code:
            return self.env["payment.method"]
        return self.env["payment.method"].search(
            [("code", "=", code), ("is_primary", "=", False)], limit=1
        )

    def _getnet_apply_pix(self, response):
        """Record the QR code of the Pix charge."""
        self.ensure_one()
        data = response.get("additional_data") or {}
        if data.get("qr_code"):
            self._l10n_br_set_pix(
                data["qr_code"],
                txid=data.get("transaction_id"),
                expiration=data.get("expiration_date_qrcode"),
            )

    def _getnet_apply_boleto(self, response, pdf=None):
        """Record the digitable line, the bar code and the PDF of the boleto."""
        self.ensure_one()
        boleto = response.get("boleto") or {}
        if not boleto.get("typeful_line"):
            return
        due_date = False
        if boleto.get("expiration_date"):
            due_date = datetime.strptime(boleto["expiration_date"], "%d/%m/%Y").date()
        self._l10n_br_set_boleto(
            boleto["typeful_line"],
            barcode=boleto.get("bar_code"),
            our_number=boleto.get("our_number"),
            due_date=due_date,
            pdf=pdf or None,
        )
