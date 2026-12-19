# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import pprint
from datetime import datetime, time, timedelta

import pytz
import requests

from odoo import _, fields, models
from odoo.exceptions import ValidationError

from odoo.addons.l10n_br_payment_gateway.utils import redact
from odoo.addons.payment import utils as payment_utils

from ..const import (
    BRAND_ALIASES,
    PAGSEGURO,
    PAYMENT_STATUS_MAPPING,
    SOFT_DESCRIPTOR_MAX_LENGTH,
)

_logger = logging.getLogger(__name__)

SAO_PAULO = "America/Sao_Paulo"


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    pagseguro_authentication_status = fields.Char(
        string="3DS Status",
        readonly=True,
        copy=False,
        help="Result of the 3D Secure authentication of the card holder "
        "(AUTHENTICATED or NOT_AUTHENTICATED).",
    )

    # === PAYMENT FLOW === #

    def _pagseguro_method(self):
        """Return the code of what the payer pays with: card, pix or boleto."""
        self.ensure_one()
        method = self.payment_method_id
        return (method.primary_payment_method_id or method).code

    def _get_specific_processing_values(self, processing_values):
        """Override of `payment` to return what the browser needs to pay.

        Note: self.ensure_one() from `_get_processing_values`
        """
        res = super()._get_specific_processing_values(processing_values)
        if self.provider_code != PAGSEGURO:
            return res
        values = {
            "access_token": payment_utils.generate_access_token(
                processing_values["reference"], processing_values["partner_id"]
            ),
            "pagseguro_method": self._pagseguro_method(),
        }
        if values["pagseguro_method"] == "card":
            values["pagseguro_public_key"] = (
                self.provider_id._pagseguro_get_public_key()
            )
            three_ds = self._pagseguro_get_3ds_values()
            if three_ds:
                values["pagseguro_3ds"] = three_ds
        return values

    def _get_specific_secret_keys(self):
        """Override of `payment`: the 3DS data holds the payer, out of the log."""
        res = super()._get_specific_secret_keys()
        if self.provider_code != PAGSEGURO:
            return res
        return {"access_token": None, "pagseguro_3ds": None}.keys()

    def _pagseguro_get_3ds_values(self):
        """Return what `PagSeguro.authenticate3DS` needs, or nothing when the
        provider does not authenticate."""
        self.ensure_one()
        provider = self.provider_id
        mode = provider.pagseguro_3ds
        if mode == "disabled":
            return {}
        try:
            session = provider._pagseguro_create_3ds_session()
        except ValidationError:
            if mode == "required":
                raise
            _logger.info(
                "no 3DS session for transaction %s: the payment goes on without it",
                self.reference,
            )
            return {}
        payer = self._l10n_br_payment_payer_data()
        address = payer["address"]
        billing = {}
        if self._pagseguro_has_address(address):
            billing = {
                "street": address["street"],
                "number": address["number"],
                "complement": address["complement"],
                "regionCode": address["state"],
                "country": "BRA",
                "city": address["city"],
                "postalCode": address["zip"],
            }
        return {
            "mode": mode,
            "session": session,
            "env": provider._pagseguro_get_sdk_env(),
            "data": {
                "customer": {
                    "name": payer["name"],
                    "email": payer["email"],
                    "phones": self._pagseguro_phones(payer),
                },
                "amount": {
                    "value": self._l10n_br_payment_amount_cents(),
                    "currency": "BRL",
                },
                "billingAddress": billing,
                "installments": self.installments,
            },
        }

    def _pagseguro_process_payment(
        self, encrypted_card=None, card_holder=None, authentication_id=None
    ):
        """Create the order at PagBank and process its answer.

        :param str encrypted_card: The card, encrypted by the SDK in the browser.
        :param str card_holder: The name on the card.
        :param str authentication_id: The id of the 3DS authentication.
        """
        self.ensure_one()
        payload = self._pagseguro_prepare_order(
            encrypted_card, card_holder, authentication_id
        )
        response = self.provider_id.sudo()._pagseguro_make_request("/orders", payload)
        _logger.info(
            "payment request response for transaction with reference %s:\n%s",
            self.reference,
            pprint.pformat(redact(response)),
        )
        self._handle_notification_data(PAGSEGURO, {"response": response})
        return response

    # === ORDER PAYLOAD === #

    @staticmethod
    def _pagseguro_phones(payer):
        phone = payer["phone"]
        if len(phone["area_code"]) == 2 and len(phone["number"]) in (8, 9):
            return [
                {
                    "country": phone["country_code"],
                    "area": phone["area_code"],
                    "number": phone["number"],
                    "type": "MOBILE",
                }
            ]
        return []

    @staticmethod
    def _pagseguro_has_address(address):
        # An empty street still comes as "," from the number and the name.
        return bool(address["street"].strip(" ,") and address["zip"])

    @staticmethod
    def _pagseguro_address(payer):
        address = payer["address"]
        if not PaymentTransaction._pagseguro_has_address(address):
            return {}
        return {
            "street": address["street"],
            "number": address["number"],
            "complement": address["complement"],
            "locality": address["district"],
            "city": address["city"],
            "region_code": address["state"],
            "country": "BRA",
            "postal_code": address["zip"],
        }

    def _pagseguro_check_payer(self, payer):
        """Pix and boleto are issued to a holder: name, document and email."""
        missing = [
            label
            for label, value in (
                (_("name"), payer["name"]),
                (_("tax ID"), payer["document"]),
                (_("email"), payer["email"]),
            )
            if not value
        ]
        if missing:
            # The names of the fields only: nothing of the payer goes in a message.
            raise ValidationError(
                _(
                    "PagSeguro: The customer data is incomplete, missing: %s.",
                    ", ".join(missing),
                )
            )

    def _pagseguro_prepare_order(
        self, encrypted_card=None, card_holder=None, authentication_id=None
    ):
        """Return the payload of the order for what the payer pays with."""
        self.ensure_one()
        method = self._pagseguro_method()
        payer = self._l10n_br_payment_payer_data()
        if method in ("pix", "boleto"):
            self._pagseguro_check_payer(payer)
        customer = {"name": payer["name"], "email": payer["email"]}
        if payer["document"]:
            customer["tax_id"] = payer["document"]
        phones = self._pagseguro_phones(payer)
        if phones:
            customer["phones"] = phones
        if method == "card":
            charge = self._pagseguro_prepare_card_charge(
                encrypted_card, card_holder or payer["name"], authentication_id
            )
        elif method == "pix":
            charge = self._pagseguro_prepare_pix_charge()
        elif method == "boleto":
            charge = self._pagseguro_prepare_boleto_charge(payer)
        else:
            raise ValidationError(
                _("PagSeguro: The payment method %s is not supported.", method)
            )
        payload = {
            "reference_id": self.reference,
            "customer": customer,
            "items": [
                {
                    "reference_id": self.reference,
                    "name": self.reference,
                    "quantity": 1,
                    "unit_amount": self._l10n_br_payment_amount_cents(self.amount),
                }
            ],
            "charges": [charge],
        }
        address = self._pagseguro_address(payer)
        if address:
            payload["shipping"] = {"address": address}
        webhook_url = self.provider_id._pagseguro_get_webhook_url()
        if webhook_url:
            payload["notification_urls"] = [webhook_url]
        return payload

    def _pagseguro_base_charge(self):
        cents = self._l10n_br_payment_amount_cents()
        return {
            "reference_id": self.reference,
            "description": self.reference[:64],
            "amount": {"value": cents, "currency": "BRL"},
        }

    def _pagseguro_buyer_interest_cents(self):
        """The interest PagBank charges the payer on top of the amount: the one of
        the issuer or gateway, not the one the company bears or charges itself."""
        self.ensure_one()
        if (
            self.installment_interest_bearer == "customer"
            and self.installment_interest_charged_by in (False, "provider")
            and self.installment_interest_amount
        ):
            return self._l10n_br_payment_amount_cents(self.installment_interest_amount)
        return 0

    def _pagseguro_prepare_card_charge(
        self, encrypted_card, card_holder, authentication_id
    ):
        if not encrypted_card:
            raise ValidationError(_("PagSeguro: No card to process the payment with."))
        provider = self.provider_id.sudo()
        if provider.pagseguro_3ds == "required" and not authentication_id:
            raise ValidationError(
                _("PagSeguro: The card holder must be authenticated (3D Secure).")
            )
        charge = self._pagseguro_base_charge()
        interest = self._pagseguro_buyer_interest_cents()
        if interest:
            # The value already holds the interest; the fee says how much of it.
            charge["amount"]["fees"] = {
                "buyer": {
                    "interest": {"total": interest, "installments": self.installments}
                }
            }
        payment_method = {
            "type": "CREDIT_CARD",
            "installments": self.installments,
            "capture": not provider.capture_manually,
            "soft_descriptor": self._pagseguro_get_soft_descriptor(),
            "card": {"encrypted": encrypted_card, "holder": {"name": card_holder}},
        }
        if authentication_id:
            payment_method["authentication_method"] = {
                "type": "THREEDS",
                "id": authentication_id,
            }
        charge["payment_method"] = payment_method
        return charge

    def _pagseguro_prepare_pix_charge(self):
        charge = self._pagseguro_base_charge()
        charge["payment_method"] = {
            "type": "PIX",
            "pix": {
                "expiration_date": self._pagseguro_pix_expiration().strftime(
                    "%Y-%m-%dT%H:%M:%SZ"
                )
            },
        }
        return charge

    def _pagseguro_pix_expiration(self):
        """Until when the Pix can be paid, in UTC: the end of the due day of an
        installment, or the validity of the provider for a checkout."""
        now = fields.Datetime.now()
        if self.move_line_id and self.due_date:
            end_of_day = pytz.timezone(SAO_PAULO).localize(
                datetime.combine(self.due_date, time(23, 59, 59))
            )
            expiration = end_of_day.astimezone(pytz.utc).replace(tzinfo=None)
            return max(expiration, now + timedelta(hours=1))
        minutes = self.provider_id.sudo().pagseguro_pix_expiration or 1440
        return now + timedelta(minutes=minutes)

    def _pagseguro_prepare_boleto_charge(self, payer):
        provider = self.provider_id.sudo()
        today = fields.Date.context_today(self.with_context(tz=SAO_PAULO))
        due_date = self.due_date or today + timedelta(
            days=provider.pagseguro_boleto_days
        )
        # PagBank refuses a due date in the past.
        due_date = max(due_date, today)
        address = self._pagseguro_address(payer)
        holder = {
            "name": payer["name"],
            "tax_id": payer["document"],
            "email": payer["email"],
        }
        if address:
            holder["address"] = {
                **address,
                "region": address["region_code"],
                "country": "Brasil",
            }
        lines = [
            line.strip()[:75]
            for line in (self.boleto_instructions or "").splitlines()
            if line.strip()
        ]
        lines = (lines + [""] * 2)[:2]
        charge = self._pagseguro_base_charge()
        charge["payment_method"] = {
            "type": "BOLETO",
            "boleto": {
                "template": "cobranca",
                "due_date": fields.Date.to_string(due_date),
                "days_until_expiration": str(provider.pagseguro_boleto_expiration_days),
                "holder": holder,
                "instruction_lines": {
                    "line_1": lines[0] or _("Pay until the due date"),
                    "line_2": lines[1] or " ",
                },
            },
        }
        return charge

    def _pagseguro_get_soft_descriptor(self):
        self.ensure_one()
        provider = self.provider_id.sudo()
        soft_descriptor = (
            provider.pagseguro_soft_descriptor or provider.company_id.name or ""
        )
        return soft_descriptor[:SOFT_DESCRIPTOR_MAX_LENGTH]

    def _pagseguro_cancel_charges(self):
        """Best effort: take back the charges of transactions that were rolled
        back, so no boleto stays at PagBank for an invoice that was not posted."""
        for tx in self.filtered("provider_reference"):
            try:
                tx._pagseguro_cancel()
            except ValidationError:
                _logger.info("could not cancel the charge of transaction %s", tx.id)

    # === CAPTURE, VOID AND REFUND === #

    def _send_capture_request(self, amount_to_capture=None):
        """Override of `payment` to capture the charge at PagBank."""
        child_tx = super()._send_capture_request(amount_to_capture=amount_to_capture)
        if self.provider_code != PAGSEGURO:
            return child_tx
        response = self.provider_id.sudo()._pagseguro_make_request(
            f"/charges/{self.provider_reference}/capture",
            {
                "amount": {
                    "value": self._l10n_br_payment_amount_cents(),
                    "currency": "BRL",
                }
            },
        )
        _logger.info(
            "capture request response for transaction with reference %s:\n%s",
            self.reference,
            pprint.pformat(redact(response)),
        )
        self._handle_notification_data(PAGSEGURO, {"response": response})
        return child_tx

    def _send_void_request(self, amount_to_void=None):
        """Override of `payment` to cancel the authorization at PagBank."""
        child_tx = super()._send_void_request(amount_to_void=amount_to_void)
        if self.provider_code != PAGSEGURO:
            return child_tx
        response = self._pagseguro_cancel()
        self._handle_notification_data(PAGSEGURO, {"response": response})
        return child_tx

    def _send_refund_request(self, amount_to_refund=None):
        """Override of `payment` to refund the charge at PagBank.

        A full refund gives back what the payer paid, interest included; a partial
        one gives back the amount asked.
        """
        refund_tx = super()._send_refund_request(amount_to_refund=amount_to_refund)
        if self.provider_code != PAGSEGURO:
            return refund_tx
        refunded = abs(refund_tx.amount)
        if self.currency_id.compare_amounts(refunded, self.amount) == 0:
            cents = self._l10n_br_payment_amount_cents()
        else:
            cents = self._l10n_br_payment_amount_cents(refunded)
        response = self._pagseguro_cancel(cents)
        refund_tx._handle_notification_data(PAGSEGURO, {"response": response})
        return refund_tx

    def _pagseguro_cancel(self, cents=None):
        """Cancel or refund the charge and return the answer of PagBank."""
        self.ensure_one()
        payload = None
        if cents is not None:
            payload = {"amount": {"value": cents, "currency": "BRL"}}
        response = self.provider_id.sudo()._pagseguro_make_request(
            f"/charges/{self.provider_reference}/cancel", payload
        )
        _logger.info(
            "cancel request response for transaction with reference %s:\n%s",
            self.reference,
            pprint.pformat(redact(response)),
        )
        return response

    # === NOTIFICATIONS === #

    @staticmethod
    def _pagseguro_split(notification_data):
        """Return the order and the charge of a notification.

        Orders answer (and notify) with their charges; the capture and the
        cancel answer, and a charge notification, are the charge itself.
        """
        payload = notification_data.get("response", notification_data) or {}
        charges = payload.get("charges")
        if charges:
            return payload, charges[0]
        if str(payload.get("id", "")).startswith("CHAR_"):
            return {}, payload
        return payload, {}

    def _get_tx_from_notification_data(self, provider_code, notification_data):
        """Override of `payment` to find the transaction of a PagBank notification."""
        tx = super()._get_tx_from_notification_data(provider_code, notification_data)
        if provider_code != PAGSEGURO or len(tx) == 1:
            return tx
        order, charge = self._pagseguro_split(notification_data)
        reference = charge.get("reference_id") or order.get("reference_id")
        if reference:
            tx = self.search(
                [("reference", "=", reference), ("provider_code", "=", PAGSEGURO)]
            )
        elif charge.get("id"):
            tx = self.search(
                [
                    ("provider_reference", "=", charge["id"]),
                    ("provider_code", "=", PAGSEGURO),
                ]
            )
        else:
            raise ValidationError(_("PagSeguro: Received data with missing reference."))
        if not tx:
            raise ValidationError(
                _("PagSeguro: No transaction found matching reference %s.", reference)
            )
        return tx

    def _process_notification_data(self, notification_data):
        """Override of `payment` to process the notification of a charge."""
        super()._process_notification_data(notification_data)
        if self.provider_code != PAGSEGURO:
            return
        order, charge = self._pagseguro_split(notification_data)
        if not charge:
            raise ValidationError(_("PagSeguro: Received data without any charge."))
        if not charge.get("status"):
            # Only the id came: ask PagBank for the charge.
            charge = self.provider_id.sudo()._pagseguro_make_request(
                f"/charges/{charge['id']}", method="GET"
            )
        status = charge.get("status")
        if not status:
            raise ValidationError(_("PagSeguro: Received data with missing status."))
        if self.state in ("done", "cancel", "error") and self.operation != "refund":
            # A notification repeated, or the echo of a refund of the charge.
            _logger.info(
                "notification with status %s ignored for transaction %s in state %s",
                status,
                self.reference,
                self.state,
            )
            return
        if self.operation != "refund":
            self._pagseguro_update_from_charge(order, charge)
        self._pagseguro_update_state(status, charge)

    def _pagseguro_update_from_charge(self, order, charge):
        """Record on the transaction what PagBank answered."""
        self.ensure_one()
        values = {}
        if charge.get("id"):
            values["provider_reference"] = charge["id"]
        method = charge.get("payment_method") or {}
        if method.get("type") == "CREDIT_CARD":
            values.update(self._pagseguro_card_values(charge, method))
        authentication = method.get("authentication_method") or {}
        if authentication.get("status"):
            values["pagseguro_authentication_status"] = authentication["status"]
        installments = method.get("installments")
        if isinstance(installments, int) and installments >= 1:
            values["installments"] = installments
        interest = (
            ((charge.get("amount") or {}).get("fees") or {}).get("buyer") or {}
        ).get("interest") or {}
        if interest.get("total") is not None:
            interest_amount = interest["total"] / 100
            if self.currency_id.compare_amounts(
                interest_amount, self.installment_interest_amount
            ):
                values["installment_interest_amount"] = interest_amount
                values["installment_interest_bearer"] = "customer"
        self.write(values)
        value = (charge.get("amount") or {}).get("value")
        if isinstance(value, int) and self.currency_id.compare_amounts(
            value / 100, self.amount_charged
        ):
            self.amount_charged = value / 100
        if method.get("type") == "PIX":
            self._pagseguro_record_pix(order, charge, method)
        elif method.get("type") == "BOLETO":
            self._pagseguro_record_boleto(charge, method)

    def _pagseguro_card_values(self, charge, method):
        values = {}
        response = charge.get("payment_response") or {}
        raw = response.get("raw_data") or {}
        nsu = raw.get("nsu") or response.get("reference")
        if nsu:
            values["acquirer_reference"] = nsu
        if raw.get("authorization_code"):
            values["authorization_code"] = raw["authorization_code"]
        brand = ((method.get("card") or {}).get("brand") or "").lower()
        brand = BRAND_ALIASES.get(brand, brand)
        brand_method = (
            self.env["payment.method"]
            .with_context(active_test=False)
            .search(
                [("code", "=", brand), ("primary_payment_method_id", "!=", False)],
                limit=1,
            )
        )
        if brand_method:
            values["card_brand_id"] = brand_method.id
        return values

    def _pagseguro_record_pix(self, order, charge, method):
        qr_codes = (
            charge.get("qr_code") or order.get("qr_codes") or order.get("qr_code")
        )
        if isinstance(qr_codes, dict):
            qr_codes = [qr_codes]
        qr_code = (qr_codes or [{}])[0]
        if not qr_code.get("text"):
            return
        expiration = (method.get("pix") or {}).get("expiration_date")
        self._l10n_br_set_pix(
            qr_code["text"],
            txid=qr_code.get("id"),
            expiration=expiration[:10] if expiration else None,
        )

    def _pagseguro_record_boleto(self, charge, method):
        boleto = method.get("boleto") or {}
        # PagBank calls `barcode` what is the digitable line (47 digits).
        digitable_line = boleto.get("barcode") or boleto.get("formatted_barcode")
        if not digitable_line:
            return
        pdf = None
        link = next(
            (
                link["href"]
                for link in charge.get("links") or []
                if link.get("media") == "application/pdf" and link.get("href")
            ),
            None,
        )
        if link and not self.boleto_pdf:
            pdf = self._pagseguro_download_pdf(link)
        self._l10n_br_set_boleto(
            digitable_line,
            our_number=boleto.get("id"),
            due_date=boleto.get("due_date"),
            pdf=pdf,
        )
        if link:
            self.provider_technical_info = link

    @staticmethod
    def _pagseguro_download_pdf(url):
        """Best effort: the boleto stays valid without the copy of its PDF."""
        if not url.startswith("https://"):
            return None
        try:
            response = requests.get(url, timeout=20)
            response.raise_for_status()
        except requests.exceptions.RequestException:
            _logger.info("could not download the boleto PDF at %s", url)
            return None
        return response.content

    def _pagseguro_update_state(self, status, charge):
        self.ensure_one()
        message = (charge.get("payment_response") or {}).get("message")
        mapping = PAYMENT_STATUS_MAPPING
        if self.operation == "refund":
            if status in mapping["done"] + mapping["cancel"]:
                self._set_done(state_message=message)
                self.env.ref("payment.cron_post_process_payment_tx")._trigger()
            elif status in mapping["error"]:
                self._set_error(
                    _("PagSeguro: The refund was refused: %s", message or "-")
                )
            return
        if status in mapping["pending"]:
            if self.state == "draft":
                self._set_pending(state_message=message)
        elif status in mapping["authorized"]:
            if self.provider_id.sudo().capture_manually:
                self._set_authorized(state_message=message)
            else:  # The capture sent along with the order did not go through.
                self._set_error(
                    _(
                        "PagSeguro: The payment was authorized but could not be "
                        "captured: %s",
                        message or _("no information given"),
                    )
                )
        elif status in mapping["done"]:
            self._set_done(state_message=message)
            # No payer browses the status page of a boleto or a Pix paid later.
            self.env.ref("payment.cron_post_process_payment_tx")._trigger()
        elif status in mapping["cancel"]:
            self._set_canceled(state_message=message)
        elif status in mapping["error"]:
            _logger.info(
                "charge of transaction %s refused: %s", self.reference, message
            )
            self._set_error(
                _(
                    "PagSeguro: The payment was refused with the following "
                    "information: %s",
                    message or _("no information given"),
                )
            )
        else:
            _logger.warning(
                "received data with invalid status %s for transaction %s",
                status,
                self.reference,
            )
            self._set_error(
                _("PagSeguro: Received data with invalid status: %s", status)
            )
