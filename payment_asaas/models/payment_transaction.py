# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import pprint
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools import format_amount

from odoo.addons.payment import utils as payment_utils

from .. import const
from ..utils import detect_brand, digits, max_installments, redact_for_log

_logger = logging.getLogger(__name__)


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    asaas_installment_id = fields.Char(
        string="Asaas Installment",
        readonly=True,
        copy=False,
        index="btree_not_null",
        help="Asaas creates one charge for each installment, all linked by this "
        "id. The provider reference is the first charge.",
    )
    asaas_net_value = fields.Monetary(
        string="Net Value (first charge)",
        readonly=True,
        copy=False,
        help="What Asaas credits for the first charge, after its fees.",
    )
    asaas_credit_date = fields.Date(
        string="Credit Date (first charge)", readonly=True, copy=False
    )
    asaas_estimated_credit_date = fields.Date(
        string="Estimated Credit Date (first charge)", readonly=True, copy=False
    )

    # === BUSINESS METHODS - PAYMENT FLOW === #

    def _get_specific_processing_values(self, processing_values):
        """Override of `payment` to return the values the card form needs."""
        res = super()._get_specific_processing_values(processing_values)
        if self.provider_code != "asaas":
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

    def _asaas_send_card_payment(self, card, device_info=None, remote_ip=None):
        """Charge the card the payer typed and handle the answer of Asaas.

        The card goes only into the request: it is neither logged nor stored.

        :param dict card: number, holder, expMonth, expYear and cvv.
        :param dict device_info: What the browser reports, for 3D Secure.
        :param str remote_ip: The IP of the payer.
        :return: The challenge URL the payer has to go to, and the error.
        :rtype: dict
        """
        self.ensure_one()
        self._ensure_provider_is_not_disabled()
        if self.state != "draft" or self.provider_reference:
            raise ValidationError(
                _("Asaas: This transaction was already sent for payment.")
            )
        payload = self._asaas_prepare_card_payload(card, device_info, remote_ip)
        self._log_sent_message()
        return self._asaas_post_payment(payload)

    def _send_payment_request(self):
        """Override of `payment` to pay with the saved card (token)."""
        if self.provider_code == "asaas" and not self.token_id:
            raise UserError(_("Asaas: The transaction is not linked to a token."))
        super()._send_payment_request()
        if self.provider_code != "asaas":
            return
        payload = self._asaas_prepare_token_payload(
            payment_utils.get_customer_ip_address()
        )
        try:
            self._asaas_post_payment(payload, raise_on_error=True)
        except ValidationError as error:
            if self.operation == "offline":
                self._set_error(str(error))
                return
            raise

    def _asaas_prepare_payload(self, customer_id, remote_ip):
        """The part of the payment request common to a typed card and a token."""
        self.ensure_one()
        values = {
            "customer": customer_id,
            "billingType": "CREDIT_CARD",
            "dueDate": fields.Date.context_today(self).isoformat(),
            "description": self.reference,
            "externalReference": self.reference,
        }
        if remote_ip:
            values["remoteIp"] = remote_ip
        amount = self.currency_id.round(self.amount_charged)
        if self.installments > 1:
            # Asaas does not add interest: the total is what the payer pays, the
            # interest of the provider included, and it splits it in installments.
            values.update(installmentCount=self.installments, totalValue=amount)
        else:
            values["value"] = amount
        if self.provider_id.capture_manually:
            if self.installments > 1:
                raise ValidationError(
                    _(
                        "Asaas: Manual capture is not available for payments in "
                        "installments."
                    )
                )
            values["authorizeOnly"] = True
        return values

    def _asaas_get_payer(self):
        """The payer with what Asaas requires of a card payment, or an error."""
        self.ensure_one()
        payer = self._l10n_br_payment_payer_data()
        required = {
            _("CPF or CNPJ"): payer["document"],
            _("e-mail"): payer["email"],
            _("zip code"): payer["address"]["zip"],
            _("phone"): payer["phone"]["number"],
        }
        missing = [label for label, value in required.items() if not value]
        if missing:
            raise ValidationError(
                _(
                    "Asaas: Complete the contact data of %(partner)s: %(fields)s.",
                    partner=self.partner_id.display_name,
                    fields=", ".join(missing),
                )
            )
        return payer

    def _asaas_prepare_card_payload(self, card, device_info, remote_ip):
        self.ensure_one()
        payer = self._asaas_get_payer()
        card = self._asaas_clean_card(card)
        brand = detect_brand(card["number"])
        if self.installments > max_installments(brand):
            raise ValidationError(
                _(
                    "Asaas: This card is accepted in up to %(count)s installments.",
                    count=max_installments(brand),
                )
            )
        provider = self.provider_id.sudo()
        customer_id = provider._asaas_get_or_create_customer(payer)
        payload = self._asaas_prepare_payload(customer_id, remote_ip)
        phone = payer["phone"]
        payload["creditCard"] = {
            "holderName": card["holder"],
            "number": card["number"],
            "expiryMonth": card["exp_month"],
            "expiryYear": card["exp_year"],
            "ccv": card["cvv"],
        }
        payload["creditCardHolderInfo"] = {
            "name": payer["name"],
            "email": payer["email"],
            "cpfCnpj": payer["document"],
            "postalCode": payer["address"]["zip"],
            "addressNumber": payer["address"]["number"],
            "phone": phone["area_code"] + phone["number"],
        }
        if payer["address"]["complement"]:
            payload["creditCardHolderInfo"]["addressComplement"] = payer["address"][
                "complement"
            ]
        if provider.asaas_three_ds:
            payload["threeDSecure"] = {"callbackUrl": self._asaas_get_callback_url()}
            payload["deviceInfo"] = {
                **self._asaas_clean_device_info(device_info),
                "remoteIp": remote_ip or "",
            }
        return payload

    def _asaas_prepare_token_payload(self, remote_ip):
        self.ensure_one()
        if self.installments > 1:
            raise ValidationError(
                _("Asaas: A saved card is charged in a single installment.")
            )
        token = self.token_id
        payload = self._asaas_prepare_payload(token.asaas_customer_id, remote_ip)
        payload["creditCardToken"] = token.provider_ref
        return payload

    @api.model
    def _asaas_clean_card(self, card):
        """Validate the card the browser sent and return it in Asaas format."""
        card = card or {}
        number = digits(card.get("number"))
        holder = (card.get("holder") or "").strip()
        month = digits(card.get("expMonth")).zfill(2)
        year = digits(card.get("expYear"))
        cvv = digits(card.get("cvv"))
        if len(year) == 2:
            year = "20" + year
        if not (
            12 <= len(number) <= 19
            and holder
            and re.fullmatch(r"0[1-9]|1[0-2]", month)
            and len(year) == 4
            and 3 <= len(cvv) <= 4
        ):
            raise ValidationError(_("Asaas: The card data is incomplete."))
        return {
            "number": number,
            "holder": holder,
            "exp_month": month,
            "exp_year": year,
            "cvv": cvv,
        }

    @api.model
    def _asaas_clean_device_info(self, device_info):
        """Keep what Asaas documents of the device and discard the rest."""
        device_info = device_info or {}
        values = {}
        for key in ("colorDepth", "screenHeight", "screenWidth", "timeZoneOffset"):
            try:
                values[key] = int(device_info[key])
            except (KeyError, TypeError, ValueError):
                continue
        for key in ("language", "userAgent"):
            if device_info.get(key):
                values[key] = str(device_info[key])[:500]
        return values

    def _asaas_get_callback_url(self):
        self.ensure_one()
        return (
            f"{self.provider_id.get_base_url()}/payment/asaas/return/{self.reference}"
        )

    def _asaas_post_payment(self, payload, raise_on_error=False):
        """Send the payment request and handle the answer.

        :return: The challenge URL and the error message.
        :rtype: dict
        """
        self.ensure_one()
        provider = self.provider_id.sudo()
        try:
            response = provider._asaas_make_request("/payments", payload=payload)
        except ValidationError as error:
            if raise_on_error:
                raise
            # Asaas declines a card with an error: the transaction is over.
            self._set_error(str(error))
            return {"challenge_url": None, "error": str(error)}
        self._handle_notification_data("asaas", {"event": None, "payment": response})
        return {
            "challenge_url": response.get("threeDSecureChallengeUrl") or None,
            "error": None,
        }

    def _asaas_fetch_payment(self):
        """Query Asaas for the first charge of the transaction and process it."""
        self.ensure_one()
        response = self.provider_id.sudo()._asaas_make_request(
            f"/payments/{self.provider_reference}", method="GET"
        )
        self._handle_notification_data("asaas", {"event": None, "payment": response})

    def _send_refund_request(self, amount_to_refund=None):
        """Override of `payment` to send a refund request to Asaas."""
        refund_tx = super()._send_refund_request(amount_to_refund=amount_to_refund)
        if self.provider_code != "asaas":
            return refund_tx
        amount = -refund_tx.amount  # The amount of a refund transaction is negative.
        payload = {}
        if self.currency_id.compare_amounts(amount, self.amount) < 0:
            payload["value"] = amount
        if self.asaas_installment_id and self.installments > 1:
            endpoint = f"/installments/{self.asaas_installment_id}/refund"
        else:
            endpoint = f"/payments/{self.provider_reference}/refund"
        response = self.provider_id.sudo()._asaas_make_request(
            endpoint, payload=payload
        )
        _logger.info(
            "Refund request response for transaction %s:\n%s",
            self.reference,
            pprint.pformat(redact_for_log(response)),
        )
        if response.get("status") == "REFUNDED":
            refund_tx._set_done()
        else:
            refund_tx._set_pending()
        return refund_tx

    def _send_capture_request(self, amount_to_capture=None):
        """Override of `payment` to capture a pre-authorized payment."""
        child_tx = super()._send_capture_request(amount_to_capture=amount_to_capture)
        if self.provider_code != "asaas":
            return child_tx
        response = self.provider_id.sudo()._asaas_make_request(
            f"/payments/{self.provider_reference}/captureAuthorizedPayment", payload={}
        )
        self._handle_notification_data("asaas", {"event": None, "payment": response})
        return child_tx

    def _send_void_request(self, amount_to_void=None):
        """Override of `payment`: Asaas has no request to void a pre-authorization."""
        child_tx = super()._send_void_request(amount_to_void=amount_to_void)
        if self.provider_code != "asaas":
            return child_tx
        raise UserError(
            _(
                "Asaas: A pre-authorization that is not captured is released by "
                "Asaas by itself when its validity ends. There is no request to "
                "void it."
            )
        )

    # === BUSINESS METHODS - NOTIFICATION PROCESSING === #

    def _get_tx_from_notification_data(self, provider_code, notification_data):
        """Override of `payment` to find the transaction of an Asaas charge.

        A payment in installments is one charge per installment: the charge id is
        the first one, the installment id is the same in all of them.
        """
        tx = super()._get_tx_from_notification_data(provider_code, notification_data)
        if provider_code != "asaas" or len(tx) == 1:
            return tx
        payment = notification_data.get("payment") or {}
        base_domain = [("provider_code", "=", "asaas"), ("operation", "!=", "refund")]
        if notification_data.get("provider_id"):
            base_domain.append(("provider_id", "=", notification_data["provider_id"]))
        for field_name, value in (
            ("provider_reference", payment.get("id")),
            ("asaas_installment_id", payment.get("installment")),
            ("reference", payment.get("externalReference")),
        ):
            if value:
                tx = self.search([*base_domain, (field_name, "=", value)], limit=1)
                if tx:
                    return tx
        raise ValidationError(
            _(
                "Asaas: No transaction found matching the payment %s.",
                payment.get("id") or payment.get("externalReference"),
            )
        )

    def _process_notification_data(self, notification_data):
        """Override of `payment` to process the transaction based on Asaas data."""
        super()._process_notification_data(notification_data)
        if self.provider_code != "asaas":
            return
        payment = notification_data.get("payment") or {}
        event = notification_data.get("event") or ""
        if event in const.REFUND_EVENTS:
            self._asaas_process_refund_event(event, payment)
        elif event in const.EVENT_CHARGEBACK:
            self._log_message_on_linked_documents(
                _(
                    "Asaas reported the chargeback event %(event)s for the payment "
                    "%(payment)s.",
                    event=event,
                    payment=payment.get("id"),
                )
            )
        else:
            self._asaas_process_charge(event, payment)

    def _asaas_process_charge(self, event, payment):
        """Update the transaction with what Asaas says of a charge."""
        self.ensure_one()
        self._asaas_update_values(payment)
        status = payment.get("status")
        if event == const.EVENT_CAPTURE_REFUSED:
            self._set_error(_("Asaas refused the capture of the card payment."))
        elif event == const.EVENT_CHALLENGE_FAILED:
            self._set_canceled(
                _("The 3D Secure challenge was failed or abandoned by the payer.")
            )
        elif event == const.EVENT_REPROVED:
            self._set_error(_("The payment was rejected by the risk analysis."))
        elif event == const.EVENT_DELETED or payment.get("deleted"):
            self._set_canceled(_("The payment was removed in Asaas."))
        elif status in const.STATUS_MAPPING["done"]:
            self._set_done()
        elif status in const.STATUS_MAPPING["authorized"]:
            self._set_authorized()
        elif status in const.STATUS_MAPPING["pending"]:
            self._set_pending()
        else:
            _logger.info(
                "Ignoring the status %s of the Asaas payment %s of transaction %s.",
                status,
                payment.get("id"),
                self.reference,
            )

    def _asaas_update_values(self, payment):
        """Record what Asaas returned about the charge and the card."""
        self.ensure_one()
        values = {}
        first_charge = (
            not self.provider_reference or payment.get("id") == self.provider_reference
        )
        if payment.get("id") and not self.provider_reference:
            values["provider_reference"] = payment["id"]
        if payment.get("installment") and not self.asaas_installment_id:
            values["asaas_installment_id"] = payment["installment"]
        if first_charge:
            values.update(self._asaas_get_settlement_values(payment))
        card = payment.get("creditCard") or {}
        brand = self._asaas_find_card_brand(card.get("creditCardBrand"))
        if brand and not self.card_brand_id:
            values["card_brand_id"] = brand.id
        for key, field_name in (
            ("nsu", "acquirer_reference"),
            ("authorizationCode", "authorization_code"),
        ):
            value = card.get(key) or payment.get(key)
            if value:
                values[field_name] = value
        if values:
            self.write(values)
        self._asaas_tokenize(payment)

    def _asaas_get_settlement_values(self, payment):
        values = {}
        if payment.get("netValue") is not None:
            values["asaas_net_value"] = payment["netValue"]
        for key, field_name in (
            ("creditDate", "asaas_credit_date"),
            ("estimatedCreditDate", "asaas_estimated_credit_date"),
        ):
            if payment.get(key):
                values[field_name] = payment[key]
        return values

    def _asaas_find_card_brand(self, brand_code):
        """The `payment.method` of a card brand, as Asaas names it (e.g. VISA)."""
        if not brand_code:
            return self.env["payment.method"]
        return (
            self.env["payment.method"]
            .with_context(active_test=False)
            .search(
                [("code", "=", brand_code.lower()), ("is_primary", "=", False)],
                limit=1,
            )
        )

    def _asaas_tokenize(self, payment):
        """Save the card as a token when the payer asked for it."""
        self.ensure_one()
        card = payment.get("creditCard") or {}
        if not (self.tokenize and card.get("creditCardToken")) or self.token_id:
            return
        token = self.env["payment.token"].create(
            {
                "provider_id": self.provider_id.id,
                "payment_method_id": self.card_brand_id.id or self.payment_method_id.id,
                "payment_details": card.get("creditCardNumber") or "",
                "partner_id": self.partner_id.id,
                "provider_ref": card["creditCardToken"],
                "asaas_customer_id": payment.get("customer"),
            }
        )
        self.token_id = token
        self._log_message_on_linked_documents(
            _("The card was saved for %s.", self.partner_id.display_name)
        )

    def _asaas_process_refund_event(self, event, payment):
        """Complete the refund requested in Odoo or record the one done in Asaas."""
        self.ensure_one()
        refunds = self.child_transaction_ids.filtered(
            lambda tx: tx.operation == "refund"
        )
        pending = refunds.filtered(lambda tx: tx.state == "pending")
        if event == const.EVENT_REFUND_IN_PROGRESS:
            return
        if pending:
            pending._set_done()
            return
        if self.installments > 1:
            self._log_message_on_linked_documents(
                _(
                    "Asaas refunded the installment %(number)s of this payment, but "
                    "the "
                    "refund was not requested in Odoo: record it by hand.",
                    number=payment.get("installmentNumber") or "?",
                )
            )
            return
        refunded = -sum(
            refunds.filtered(lambda tx: tx.state == "done").mapped("amount")
        )
        amount = self.amount - refunded
        if event == const.EVENT_PARTIALLY_REFUNDED:
            amount = (
                sum(
                    refund["value"]
                    for refund in payment.get("refunds") or []
                    if refund.get("status") == "DONE" and refund.get("value")
                )
                - refunded
            )
        if self.currency_id.compare_amounts(amount, 0) > 0:
            refund_tx = self._create_child_transaction(amount, is_refund=True)
            refund_tx._set_done()
            self._log_message_on_linked_documents(
                _(
                    "Asaas refunded %(amount)s outside Odoo.",
                    amount=format_amount(self.env, amount, self.currency_id),
                )
            )
