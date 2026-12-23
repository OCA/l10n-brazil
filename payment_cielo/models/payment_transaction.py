# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import pprint
from datetime import timedelta

from odoo import _, fields, models
from odoo.exceptions import UserError, ValidationError

from odoo.addons.payment import utils as payment_utils

from .. import const
from ..utils import (
    alphanumeric,
    digitable_line_from_barcode,
    only_letters,
    redact_payload,
)

_logger = logging.getLogger(__name__)


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    # === HELPERS === #

    def _cielo_method_kind(self):
        """Return what the transaction pays with: `card`, `pix` or `boleto`."""
        self.ensure_one()
        method = self.payment_method_id.primary_payment_method_id or (
            self.payment_method_id
        )
        return method.code if method.code in ("pix", "boleto") else "card"

    def _cielo_merchant_order_id(self):
        """Return the `MerchantOrderId` of the transaction.

        Cielo takes letters and digits only, up to 25 characters for Pix and
        boleto, so the reference is stripped, and a long one keeps its id for
        the sake of uniqueness.
        """
        self.ensure_one()
        order_id = alphanumeric(self.reference)
        limit = const.MERCHANT_ORDER_ID_MAX_LENGTH
        if len(order_id) > limit:
            suffix = f"X{self.id}"
            order_id = order_id[: limit - len(suffix)] + suffix
        return order_id

    def _cielo_amount_cents(self, amount=None):
        """Return the amount sent to Cielo, in cents.

        It is the amount of the transaction in every case. For the interest of
        the issuer Cielo does not compute anything: the issuer charges the payer
        on top of the amount sent, so `amount_charged` is not what goes here.
        """
        self.ensure_one()
        value = self.amount if amount is None else abs(amount)
        return payment_utils.to_minor_currency_units(value, self.currency_id)

    def _cielo_customer_payload(self):
        self.ensure_one()
        payer = self._l10n_br_payment_payer_data()
        customer = {"Name": only_letters(payer["name"])}
        if payer["document"]:
            customer["Identity"] = payer["document"]
            customer["IdentityType"] = payer["document_type"]
        if payer["email"]:
            customer["Email"] = payer["email"]
        return customer

    def _cielo_installment_payload(self):
        """Return the installments of the payment, and who finances them.

        The interest paid by the customer is the issuer's (`ByIssuer`): the
        issuer charges the payer, Cielo only gets the amount without interest.
        The interest absorbed by the company, the installments without interest
        and the surcharge added by the store (already inside the amount) are
        financed by the store (`ByMerchant`).
        """
        self.ensure_one()
        if self.installments <= 1:
            return {"Installments": 1}
        by_issuer = self.installment_interest_bearer == "customer" and (
            self.installment_interest_charged_by in (False, "provider")
        )
        return {
            "Installments": self.installments,
            "Interest": "ByIssuer" if by_issuer else "ByMerchant",
        }

    def _cielo_log_response(self, name, response_content):
        _logger.info(
            "%s response for transaction with reference %s:\n%s",
            name,
            self.reference,
            pprint.pformat(redact_payload(response_content)),
        )

    # === BUSINESS METHODS === #

    def _get_specific_processing_values(self, processing_values):
        """Override of `payment` to return an access token as processing values.

        The access token allows the inline form to prove that the payment values
        it sends back to the Cielo routes were not tampered with. A Pix or boleto
        is issued here: the payer has nothing else to fill in.

        Note: self.ensure_one() from `_get_processing_values`
        """
        res = super()._get_specific_processing_values(processing_values)
        if self.provider_code != "cielo":
            return res

        kind = self._cielo_method_kind()
        if kind in ("pix", "boleto") and self.state == "draft":
            self._cielo_create_charge(kind)
        return {
            **res,
            "access_token": payment_utils.generate_access_token(
                processing_values["reference"], processing_values["partner_id"]
            ),
        }

    def _send_payment_request(self):
        """Override of `payment` to send a payment request to Cielo.

        Note: self.ensure_one()

        :raise UserError: If the transaction is not linked to a token.
        """
        if self.provider_code == "cielo" and not self.token_id:
            raise UserError(_("Cielo: The transaction is not linked to a token."))
        super()._send_payment_request()
        if self.provider_code != "cielo":
            return

        response_content = self._cielo_create_sale()
        self._handle_notification_data("cielo", {"response": response_content})

    # --- Card --- #

    def _cielo_create_sale(self, card_data=None, external_authentication=None):
        """Create the card sale on Cielo and return the content of the response.

        The card is charged right away unless the provider is configured for
        manual capture, in which case the payment is only authorized. Validation
        transactions are always authorized only, as they are voided afterwards.

        :param dict card_data: The card details of a direct payment, with the
            keys `card_number`, `card_holder`, `card_expiry` and
            `card_verification_code`.
        :param dict external_authentication: What the 3DS script of the browser
            returned.
        :rtype: dict
        """
        self.ensure_one()

        capture = (
            not self.provider_id.capture_manually and self.operation != "validation"
        )
        payment = {
            "Type": "CreditCard",
            "Amount": self._cielo_amount_cents(),
            "Capture": capture,
            "CreditCard": self._cielo_prepare_card_payload(card_data),
            **self._cielo_installment_payload(),
        }
        payment.update(self._cielo_prepare_authentication(external_authentication))
        soft_descriptor = self.provider_id.cielo_soft_descriptor
        if soft_descriptor:
            payment["SoftDescriptor"] = soft_descriptor[
                : const.SOFT_DESCRIPTOR_MAX_LENGTH
            ]
        payload = {
            "MerchantOrderId": self._cielo_merchant_order_id(),
            "Customer": self._cielo_customer_payload(),
            "Payment": payment,
        }
        response_content = self.provider_id._cielo_make_request("/1/sales", payload)
        self._cielo_log_response("payment request", response_content)
        return response_content

    def _cielo_prepare_card_payload(self, card_data=None):
        """Return the `CreditCard` part of the payload of a sale.

        Either the card details of a direct payment or the card token of the
        token linked to the transaction are sent. The card number never reaches
        the database: Cielo returns a card token that is saved instead, when the
        customer asked for their card to be saved.

        :raise ValidationError: If neither card details nor a token are provided,
            or if the brand does not take the installments asked for.
        """
        self.ensure_one()

        if card_data:
            card_number = (card_data.get("card_number") or "").replace(" ", "")
            brand = const.get_card_brand(card_number)
            if not brand:
                raise ValidationError(
                    _("Cielo: The brand of the card is not supported.")
                )
            self._cielo_check_installments_for_brand(brand)
            return {
                "CardNumber": card_number,
                "Holder": card_data.get("card_holder") or "",
                "ExpirationDate": self._cielo_format_expiration_date(
                    card_data.get("card_expiry")
                ),
                "SecurityCode": card_data.get("card_verification_code") or "",
                "Brand": brand,
                "SaveCard": bool(self.tokenize),
            }
        elif self.token_id:
            return {
                "CardToken": self.token_id.provider_ref,
                "Brand": self.token_id.cielo_card_brand,
            }
        raise ValidationError(
            _("Cielo: No card details nor card token to process the payment with.")
        )

    def _cielo_check_installments_for_brand(self, brand):
        self.ensure_one()
        if self.installments > 1 and brand in const.SINGLE_INSTALLMENT_BRANDS:
            raise ValidationError(
                _(
                    "Cielo: %s cards can only be paid in a single installment.",
                    brand,
                )
            )

    def _cielo_format_expiration_date(self, card_expiry):
        """Return the expiration date in the `MM/YYYY` format expected by Cielo.

        Both `MM/YY` and `MM/YYYY` are accepted, with or without spaces.

        :raise ValidationError: If the expiration date cannot be parsed.
        """
        digits = "".join(char for char in (card_expiry or "") if char.isdigit())
        if len(digits) not in (4, 6):
            raise ValidationError(
                _("Cielo: The expiration date of the card is invalid.")
            )

        month, year = digits[:2], digits[2:]
        if len(year) == 2:
            year = f"20{year}"
        if not 1 <= int(month) <= 12:
            raise ValidationError(
                _("Cielo: The expiration date of the card is invalid.")
            )
        return f"{month}/{year}"

    def _cielo_prepare_authentication(self, external_authentication):
        """Return the 3DS part of the payment, from what the browser reports.

        The result of the script is only forwarded, never trusted: Cielo and the
        issuer check it. Only the known keys go on. A provider that requires 3DS
        refuses a payment the script did not authenticate.

        :raise ValidationError: If 3DS is required and the card was not
            authenticated.
        """
        self.ensure_one()
        mode = self.provider_id.cielo_3ds_mode
        if mode == "disabled" or self.token_id:
            return {}
        data = {
            key: external_authentication[key]
            for key in const.EXTERNAL_AUTHENTICATION_KEYS
            if (external_authentication or {}).get(key) not in (None, "")
        }
        authenticated = bool(data.get("Cavv"))
        if mode == "required" and not authenticated:
            raise ValidationError(
                _("Cielo: The card could not be authenticated, so it was not charged.")
            )
        if "Eci" in data:
            try:
                data["Eci"] = int(data["Eci"])
            except (TypeError, ValueError):
                data.pop("Eci")
        return {
            "Authenticate": authenticated,
            **({"ExternalAuthentication": data} if data else {}),
        }

    def _cielo_get_3ds_params(self, ip_address):
        """Return what the browser needs to authenticate the card with 3DS.

        The order number, the amount and the installments come from the
        transaction, never from the browser. The `fields` are the values of the
        `bpmpi_*` classes the script reads.

        :param str ip_address: The IP address of the payer.
        :rtype: dict
        :raise ValidationError: If 3DS is disabled for the provider.
        """
        self.ensure_one()
        provider = self.provider_id
        if not provider._cielo_3ds_enabled():
            raise ValidationError(_("Cielo: 3DS authentication is not enabled."))
        payer = self._l10n_br_payment_payer_data()
        address = payer["address"]
        phone = payer["phone"]
        mpi = const.MPI_URLS[provider._cielo_environment()]
        fields_ = {
            "bpmpi_auth": "true",
            "bpmpi_ordernumber": self._cielo_merchant_order_id(),
            "bpmpi_currency": "BRL",
            "bpmpi_totalamount": str(self._cielo_amount_cents()),
            "bpmpi_installments": str(max(self.installments, 1)),
            "bpmpi_paymentmethod": "Credit",
            "bpmpi_order_productcode": "PHY",
            "bpmpi_transaction_mode": "S",
            "bpmpi_device_channel": "Browser",
            "bpmpi_device_ipaddress": ip_address or "",
            "bpmpi_billto_customerid": payer["document"],
            "bpmpi_billto_contactname": payer["name"],
            "bpmpi_billto_email": payer["email"],
            "bpmpi_billto_phonenumber": (
                f"{phone['country_code']}{phone['area_code']}{phone['number']}"
            ),
            "bpmpi_billto_street1": f"{address['street']} {address['number']}".strip(),
            "bpmpi_billto_street2": " ".join(
                filter(None, (address["complement"], address["district"]))
            ),
            "bpmpi_billto_city": address["city"],
            "bpmpi_billto_state": address["state"],
            "bpmpi_billto_zipcode": address["zip"],
            "bpmpi_billto_country": address["country"],
        }
        return {
            "access_token": provider._cielo_get_3ds_access_token(),
            "environment": mpi["environment"],
            "script_url": mpi["script"],
            "fields": fields_,
        }

    # --- Pix and boleto --- #

    def _cielo_create_charge(self, kind):
        """Issue the Pix or boleto on Cielo and record it on the transaction.

        :param str kind: `pix` or `boleto`.
        """
        self.ensure_one()
        if kind == "pix":
            payload = self._cielo_prepare_pix_payload()
        else:
            payload = self._cielo_prepare_boleto_payload()
        response_content = self.provider_id._cielo_make_request("/1/sales", payload)
        self._cielo_log_response(f"{kind} request", response_content)
        self._handle_notification_data("cielo", {"response": response_content})

    def _cielo_prepare_pix_payload(self):
        self.ensure_one()
        provider = self.provider_id
        customer = self._cielo_customer_payload()
        customer.pop("Email", None)
        payment = {
            "Type": "Pix",
            "Provider": provider.cielo_pix_provider or "Cielo2",
            "Amount": self._cielo_amount_cents(),
        }
        if payment["Provider"] == "Cielo2":
            payment["QrCode"] = {"Expiration": self._cielo_pix_expiration()}
        return {
            "MerchantOrderId": self._cielo_merchant_order_id(),
            "Customer": customer,
            "Payment": payment,
        }

    def _cielo_pix_expiration(self):
        """Return how long the QR code lives, in seconds: 24 hours at most."""
        self.ensure_one()
        seconds = (self.provider_id.cielo_pix_expiration or 1440) * 60
        return max(60, min(seconds, const.PIX_MAX_EXPIRATION))

    def _cielo_prepare_boleto_payload(self):
        self.ensure_one()
        provider = self.provider_id
        payer = self._l10n_br_payment_payer_data()
        address = payer["address"]
        if not self.due_date:
            self.due_date = fields.Date.context_today(self) + timedelta(
                days=provider.cielo_boleto_days or 0
            )
        is_bb = provider.cielo_boleto_provider == "BancoDoBrasil3"
        customer = self._cielo_customer_payload()
        customer["Name"] = only_letters(payer["name"], upper=is_bb)[
            : 60 if is_bb else 34
        ]
        customer.pop("Email", None)
        customer["Address"] = {
            "Street": address["street"],
            "Number": address["number"],
            "Complement": address["complement"],
            "ZipCode": address["zip"],
            "District": address["district"],
            "City": address["city"],
            "State": address["state"],
            "Country": "BRA",
        }
        assignor = provider.company_id.partner_id
        instructions = self.boleto_instructions or provider.cielo_boleto_instructions
        payment = {
            "Type": "Boleto",
            "Provider": provider.cielo_boleto_provider or "Bradesco2",
            "Amount": self._cielo_amount_cents(),
            "BoletoNumber": self.id,
            "Assignor": (assignor.name or "")[:200],
            "Address": assignor.street or "",
            "Identification": "".join(c for c in (assignor.vat or "") if c.isalnum()),
            "ExpirationDate": fields.Date.to_string(self.due_date),
            "Demonstrative": (self.reference or "")[:255],
        }
        if instructions:
            payment["Instructions"] = instructions[:255]
        return {
            "MerchantOrderId": self._cielo_merchant_order_id(),
            "Customer": customer,
            "Payment": payment,
        }

    def _cielo_record_charge(self, payment_data):
        """Record the Pix code or the boleto that Cielo issued."""
        self.ensure_one()
        if payment_data.get("QrCodeString"):
            expiration = (payment_data.get("QrCode") or {}).get(
                "Expiration"
            ) or self._cielo_pix_expiration()
            self._l10n_br_set_pix(
                payment_data["QrCodeString"],
                txid=payment_data.get("PaymentId"),
                expiration=fields.Date.context_today(self)
                + timedelta(seconds=int(expiration)),
            )
        elif payment_data.get("BarCodeNumber") or payment_data.get("DigitableLine"):
            barcode = payment_data.get("BarCodeNumber")
            digitable_line = payment_data.get(
                "DigitableLine"
            ) or digitable_line_from_barcode(barcode)
            self._l10n_br_set_boleto(
                digitable_line,
                barcode=barcode,
                our_number=payment_data.get("Number"),
                due_date=payment_data.get("ExpirationDate"),
            )
            if payment_data.get("Url"):
                self.provider_technical_info = _("Boleto: %s", payment_data["Url"])

    # --- Capture, void and refund --- #

    def _send_capture_request(self, amount_to_capture=None):
        """Override of `payment` to send a capture request to Cielo."""
        child_capture_tx = super()._send_capture_request(
            amount_to_capture=amount_to_capture
        )
        if self.provider_code != "cielo":
            return child_capture_tx

        response_content = self.provider_id._cielo_make_request(
            f"/1/sales/{self.provider_reference}/capture"
            f"?amount={self._cielo_amount_cents()}",
            method="PUT",
        )
        self._cielo_log_response("capture request", response_content)
        self._handle_notification_data("cielo", {"response": response_content})
        return child_capture_tx

    def _send_void_request(self, amount_to_void=None):
        """Override of `payment` to send a void request to Cielo."""
        child_void_tx = super()._send_void_request(amount_to_void=amount_to_void)
        if self.provider_code != "cielo":
            return child_void_tx

        response_content = self._cielo_void()
        self._handle_notification_data("cielo", {"response": response_content})
        return child_void_tx

    def _send_refund_request(self, amount_to_refund=None):
        """Override of `payment` to send a refund request to Cielo.

        Cielo refunds a captured payment, in full or in part, with the very same
        endpoint used to void an authorization.
        """
        if self.provider_code != "cielo":
            return super()._send_refund_request(amount_to_refund=amount_to_refund)

        refund_tx = super()._send_refund_request(amount_to_refund=amount_to_refund)
        response_content = self._cielo_void(amount=refund_tx.amount)
        refund_tx._handle_notification_data("cielo", {"response": response_content})
        return refund_tx

    def _cielo_void(self, amount=None):
        """Void or refund the payment on Cielo and return the response content.

        :param float amount: The amount to void; the whole payment if omitted.
        """
        self.ensure_one()

        endpoint = f"/1/sales/{self.provider_reference}/void"
        if amount is not None:
            endpoint = f"{endpoint}?amount={self._cielo_amount_cents(amount)}"
        response_content = self.provider_id._cielo_make_request(endpoint, method="PUT")
        self._cielo_log_response("void request", response_content)
        return response_content

    # --- Notifications --- #

    def _get_tx_from_notification_data(self, provider_code, notification_data):
        """Override of `payment` to find the transaction based on Cielo data."""
        tx = super()._get_tx_from_notification_data(provider_code, notification_data)
        if provider_code != "cielo" or len(tx) == 1:
            return tx

        reference = notification_data.get("reference")
        payment_id = notification_data.get("payment_id")
        if reference:
            domain = [("reference", "=", reference)]
        elif payment_id:
            domain = [("provider_reference", "=", payment_id)]
        else:
            raise ValidationError(_("Cielo: Received data with missing reference."))
        tx = self.search([*domain, ("provider_code", "=", "cielo")], limit=1)
        if not tx:
            raise ValidationError(
                _("Cielo: No transaction found matching %s.", reference or payment_id)
            )
        return tx

    def _process_notification_data(self, notification_data):
        """Override of `payment` to process the transaction based on Cielo data.

        Note: self.ensure_one()

        :raise ValidationError: If inconsistent data are received.
        """
        super()._process_notification_data(notification_data)
        if self.provider_code != "cielo":
            return

        response_content = notification_data.get("response") or {}
        # Sales and queries answer with the payment wrapped in a `Payment` key,
        # while capture and void requests answer with the payment itself.
        payment_data = response_content.get("Payment", response_content)

        status = payment_data.get("Status")
        if status is None:
            raise ValidationError(_("Cielo: Received data with missing status."))
        self._cielo_record_details(payment_data)

        state_message = payment_data.get("ReturnMessage") or payment_data.get(
            "ReasonMessage"
        )
        if self.operation == "refund":
            self._cielo_process_refund(payment_data, state_message)
        elif self._cielo_method_kind() in ("pix", "boleto"):
            self._cielo_process_charge(status, state_message)
        else:
            self._cielo_process_card(payment_data, status, state_message)

    def _cielo_record_details(self, payment_data):
        """Record on the transaction what Cielo returned about the payment."""
        self.ensure_one()
        values = {}
        if payment_data.get("PaymentId"):
            values["provider_reference"] = payment_data["PaymentId"]
        if payment_data.get("ProofOfSale"):
            values["acquirer_reference"] = payment_data["ProofOfSale"]
        if payment_data.get("AuthorizationCode"):
            values["authorization_code"] = payment_data["AuthorizationCode"]
        brand = (payment_data.get("CreditCard") or {}).get("Brand")
        brand_code = const.BRAND_PAYMENT_METHOD_CODES.get(brand)
        if brand_code:
            method = (
                self.env["payment.method"]
                .with_context(active_test=False)
                .search([("code", "=", brand_code)], limit=1)
            )
            if method:
                values["card_brand_id"] = method.id
        installments = payment_data.get("Installments")
        if isinstance(installments, int) and installments >= 1:
            if installments != self.installments:
                _logger.warning(
                    "Cielo answered %s installments for transaction %s, asked for %s",
                    installments,
                    self.reference,
                    self.installments,
                )
            values["installments"] = installments
        amount = payment_data.get("Amount")
        if (
            isinstance(amount, int)
            and self.operation != "refund"
            and amount != self._cielo_amount_cents()
        ):
            _logger.warning(
                "Cielo answered an amount of %s cents for transaction %s, sent %s",
                amount,
                self.reference,
                self._cielo_amount_cents(),
            )
        if values:
            self.write(values)
        self._cielo_record_charge(payment_data)

    def _cielo_process_refund(self, payment_data, state_message):
        if (
            payment_data.get("Status")
            in (
                const.STATUS_VOIDED,
                const.STATUS_REFUNDED,
            )
            or str(payment_data.get("ReturnCode")) in const.VOID_SUCCESS_CODES
        ):
            self._set_done(state_message=state_message)
            # Post-process now: no customer browses its portal page.
            self.env.ref("payment.cron_post_process_payment_tx")._trigger()
        else:
            self._set_error(
                _(
                    "Cielo: The refund was refused with the following "
                    "information: %s",
                    state_message or _("no information given"),
                )
            )

    def _cielo_process_charge(self, status, state_message):
        """Pix and boleto: pending until paid."""
        mapping = const.CHARGE_STATUS_MAPPING
        if status in mapping["pending"]:
            self._set_pending(state_message=state_message)
        elif status in mapping["done"]:
            self._set_done(state_message=state_message)
        elif status in mapping["cancel"]:
            if self.state == "done":
                # Refunded after it was paid: the refund has its own transaction.
                _logger.info(
                    "ignoring status %s of the paid transaction %s",
                    status,
                    self.reference,
                )
            else:
                self._set_canceled(state_message=state_message)
        else:
            self._set_error(
                _(
                    "Cielo: The charge could not be issued: %s",
                    state_message or _("no information given"),
                )
            )

    def _cielo_process_card(self, payment_data, status, state_message):
        mapping = const.PAYMENT_STATUS_MAPPING
        if status in mapping["pending"]:
            self._set_pending(state_message=state_message)
        elif status in mapping["authorized"]:
            self._cielo_tokenize_from_notification_data(payment_data)
            if self.operation == "validation":
                self._set_authorized(state_message=state_message)
                self._send_void_request()  # Last, as it processes the response.
            elif self.provider_id.capture_manually:
                self._set_authorized(state_message=state_message)
            else:  # The capture requested along with the sale did not go through.
                self._set_error(
                    _(
                        "Cielo: The payment was authorized but could not be "
                        "captured: %s",
                        state_message or _("no information given"),
                    )
                )
        elif status in mapping["done"]:
            self._cielo_tokenize_from_notification_data(payment_data)
            self._set_done(state_message=state_message)
        elif status in mapping["cancel"]:
            if self.operation == "validation" and self.state == "authorized":
                # The validation authorization was voided as expected.
                self._set_done(state_message=state_message)
            elif self.state == "done":
                # Refunded after it was paid: the refund has its own transaction.
                _logger.info(
                    "ignoring status %s of the paid transaction %s",
                    status,
                    self.reference,
                )
            else:
                self._set_canceled(state_message=state_message)
        elif status in mapping["error"]:
            _logger.warning(
                "received data with status %(status)s for transaction with reference "
                "%(ref)s: %(message)s",
                {"status": status, "ref": self.reference, "message": state_message},
            )
            self._set_error(
                _(
                    "Cielo: The payment was refused with the following information: %s",
                    state_message or _("no information given"),
                )
            )
        else:
            _logger.warning(
                "received data with invalid status %(status)s for transaction with "
                "reference %(ref)s",
                {"status": status, "ref": self.reference},
            )
            self._set_error(_("Cielo: Received data with invalid status: %s", status))

    def _cielo_tokenize_from_notification_data(self, payment_data):
        """Create a token from the card token returned by Cielo, if requested.

        Note: self.ensure_one()
        """
        self.ensure_one()

        if not self.tokenize or self.token_id:
            return

        card_data = payment_data.get("CreditCard") or {}
        card_token = card_data.get("CardToken")
        if not card_token:
            _logger.warning(
                "tokenization was requested but Cielo did not return a card token "
                "for transaction with reference %s",
                self.reference,
            )
            return

        token = self.env["payment.token"].create(
            {
                "provider_id": self.provider_id.id,
                "payment_method_id": self.payment_method_id.id,
                "payment_details": (card_data.get("CardNumber") or "")[-4:],
                "partner_id": self.partner_id.id,
                "provider_ref": card_token,
                "cielo_card_brand": card_data.get("Brand"),
            }
        )
        self.write({"token_id": token.id, "tokenize": False})
        _logger.info(
            "created token with id %(token_id)s for partner with id %(partner_id)s "
            "from transaction with reference %(ref)s",
            {
                "token_id": token.id,
                "partner_id": self.partner_id.id,
                "ref": self.reference,
            },
        )
