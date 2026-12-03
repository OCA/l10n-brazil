# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
import pprint
from datetime import datetime, time, timedelta

from odoo import _, fields, models
from odoo.exceptions import ValidationError
from odoo.tools.misc import hmac as hmac_tool

from .. import const

_logger = logging.getLogger(__name__)

# Status of the last transaction of a cancelled card charge that settle a refund.
REFUND_DONE = ("refunded", "partial_refunded", "voided", "partial_void")
REFUND_ERROR = ("error_on_refunding", "error_on_voiding")


class PaymentTransaction(models.Model):
    _inherit = "payment.transaction"

    pagarme_order_id = fields.Char(
        string="Pagar.me Order", readonly=True, copy=False, index=True
    )

    # === PROCESSING VALUES ===#

    def _get_specific_processing_values(self, processing_values):
        res = super()._get_specific_processing_values(processing_values)
        if self.provider_code != "pagarme":
            return res
        values = {
            "access_token": self._pagarme_generate_access_token(
                processing_values["reference"], processing_values["partner_id"]
            ),
        }
        if (
            self._pagarme_get_kind() == "credit_card"
            and self.provider_id.pagarme_3ds != "off"
        ):
            values["tds_order"] = self._pagarme_prepare_3ds_order()
        return {**res, **values}

    def _pagarme_generate_access_token(self, *values):
        """Same token as `payment.utils.generate_access_token`, without needing a
        request: the controller checks it with `check_access_token`."""
        token_str = "|".join(str(value) for value in values)
        return hmac_tool(self.env(su=True), "generate_access_token", token_str)

    def _get_specific_secret_keys(self):
        if self.provider_code == "pagarme":
            return {"access_token": None, "tds_order": None}.keys()
        return super()._get_specific_secret_keys()

    def _get_specific_rendering_values(self, processing_values):
        """Pix and boleto: the order is issued here and the payer goes to the
        status page, which shows the code. The card is the direct flow."""
        res = super()._get_specific_rendering_values(processing_values)
        if self.provider_code != "pagarme":
            return res
        try:
            self._pagarme_create_order()
        except ValidationError as error:
            self._set_error(str(error))
        return {"api_url": "/payment/status"}

    # === ORDER ===#

    def _pagarme_get_kind(self):
        """`credit_card`, `pix` or `boleto`: the payment method of the Pagar.me
        payment this transaction asks for."""
        self.ensure_one()
        method = self.payment_method_id
        code = method.primary_payment_method_id.code or method.code
        return const.PAYMENT_METHODS.get(code, "credit_card")

    def _pagarme_prepare_billing_address(self, payer=None):
        payer = payer or self._l10n_br_payment_payer_data()
        address = payer["address"]
        return {
            "line_1": ", ".join(
                filter(
                    None, [address["number"], address["street"], address["district"]]
                )
            ),
            "line_2": address["complement"],
            "zip_code": address["zip"],
            "city": address["city"],
            "state": address["state"],
            "country": address["country"],
        }

    def _pagarme_prepare_customer(self, payer=None):
        payer = payer or self._l10n_br_payment_payer_data()
        customer = {
            "name": payer["name"][:64],
            "email": payer["email"][:64],
            "code": str(self.partner_id.id),
            "address": self._pagarme_prepare_billing_address(payer),
        }
        if payer["document"]:
            customer.update(
                {
                    "document": payer["document"],
                    "document_type": payer["document_type"],
                    "type": "company"
                    if payer["document_type"] == "CNPJ"
                    else "individual",
                }
            )
        phone = payer["phone"]
        if phone["number"]:
            customer["phones"] = {"mobile_phone": dict(phone)}
        return customer

    def _pagarme_prepare_items(self):
        """The amount of the transaction and, when the payer pays interest on top,
        the interest as a second item (the order amount is the sum of the items)."""
        self.ensure_one()
        items = [
            {
                "amount": self._l10n_br_payment_amount_cents(self.amount),
                "description": self._pagarme_get_description(),
                "quantity": 1,
                "code": self.reference[:52],
            }
        ]
        interest = self.currency_id.round(self.amount_charged - self.amount)
        if self.currency_id.compare_amounts(interest, 0.0) > 0:
            items.append(
                {
                    "amount": self._l10n_br_payment_amount_cents(interest),
                    "description": _("Installment interest (%sx)", self.installments),
                    "quantity": 1,
                    "code": f"{self.reference[:45]}-JUR",
                }
            )
        return items

    def _pagarme_get_description(self):
        self.ensure_one()
        return f"{self.company_id.name} {self.reference}"[:256]

    def _pagarme_prepare_3ds_order(self):
        """The order the 3DS library of Stone wants, without the card (the browser
        adds the number, holder and expiry)."""
        self.ensure_one()
        payer = self._l10n_br_payment_payer_data()
        customer = {
            "name": payer["name"],
            "email": payer["email"],
            "code": str(self.partner_id.id),
        }
        if payer["document"]:
            customer["document"] = payer["document"]
        if payer["phone"]["number"]:
            customer["phones"] = {"mobile_phone": dict(payer["phone"])}
        return {
            "customer": customer,
            "items": [
                {"description": self._pagarme_get_description(), "code": self.reference}
            ],
            "payments": [
                {
                    "payment_method": "credit_card",
                    "amount": self._l10n_br_payment_amount_cents(),
                    "credit_card": {
                        "card": {
                            "billing_address": self._pagarme_prepare_billing_address(
                                payer
                            )
                        }
                    },
                }
            ],
            "requestor_url": self.provider_id.get_base_url(),
        }

    def _pagarme_prepare_card_payment(self, card_token, authentication=None):
        self.ensure_one()
        provider = self.provider_id
        credit_card = {
            "installments": self.installments,
            "operation_type": "auth_only"
            if provider.capture_manually
            else "auth_and_capture",
            "card_token": card_token,
            # The billing address is not part of the token.
            "card": {"billing_address": self._pagarme_prepare_billing_address()},
        }
        if provider.pagarme_statement_descriptor:
            credit_card["statement_descriptor"] = provider.pagarme_statement_descriptor
        if authentication:
            credit_card["authentication"] = authentication
        return {"payment_method": "credit_card", "credit_card": credit_card}

    def _pagarme_prepare_pix_payment(self):
        self.ensure_one()
        return {
            "payment_method": "pix",
            "pix": {
                "expires_in": self._pagarme_get_pix_expires_in(),
                "additional_information": [
                    {"name": "Reference", "value": self.reference[:50]}
                ],
            },
        }

    def _pagarme_get_pix_expires_in(self):
        """Seconds to the end of the due day of an installment, or the provider
        setting for a checkout payment."""
        self.ensure_one()
        provider = self.provider_id
        if not (self.move_line_id and self.due_date):
            return max(provider.pagarme_pix_expiration, 60)
        # The end of the due day in Brazil (UTC-3).
        end = datetime.combine(self.due_date + timedelta(days=1), time(3, 0))
        return max(int((end - fields.Datetime.now()).total_seconds()), 3600)

    def _pagarme_prepare_boleto_payment(self):
        self.ensure_one()
        today = fields.Date.context_today(self)
        due_date = self.due_date or today + timedelta(
            days=max(self.provider_id.pagarme_boleto_days, 0)
        )
        boleto = {
            "due_at": f"{max(due_date, today).isoformat()}T00:00:00Z",
            "document_number": self.reference[:16],
        }
        instructions = self.boleto_instructions
        if instructions:
            boleto["instructions"] = instructions[:256]
        if self.boleto_interest:
            boleto["interest"] = {
                "days": 1,
                "type": "percentage",
                "amount": self.boleto_interest,
            }
        if self.boleto_penalty:
            boleto["fine"] = {
                "days": 1,
                "type": "percentage",
                "amount": self.boleto_penalty,
            }
        return {"payment_method": "boleto", "boleto": boleto}

    def _pagarme_prepare_order_payload(self, card_token=None, authentication=None):
        self.ensure_one()
        kind = self._pagarme_get_kind()
        if kind == "pix":
            payment = self._pagarme_prepare_pix_payment()
        elif kind == "boleto":
            payment = self._pagarme_prepare_boleto_payment()
        else:
            if not card_token:
                raise ValidationError(_("Pagar.me: The card token is missing."))
            payment = self._pagarme_prepare_card_payment(card_token, authentication)
        return {
            "code": self.reference[:52],
            "items": self._pagarme_prepare_items(),
            "customer": self._pagarme_prepare_customer(),
            "payments": [payment],
            "closed": True,
            "metadata": {"odoo_reference": self.reference},
        }

    def _pagarme_create_order(self, card_token=None, authentication=None):
        """Issue the order at Pagar.me and process its answer.

        A transaction that already has its order is not charged twice: the order
        is read back instead.

        :raise ValidationError: If the API refuses the order.
        """
        self.ensure_one()
        if self.pagarme_order_id:
            return self._pagarme_refresh()
        payload = self._pagarme_prepare_order_payload(card_token, authentication)
        order = self.provider_id._pagarme_make_request("orders", payload)
        self.pagarme_order_id = order.get("id")
        self._handle_notification_data(
            "pagarme", {"reference": self.reference, "order": order}
        )
        return self

    def _pagarme_refresh(self):
        """Read the order at Pagar.me and process it: what the webhook does."""
        self.ensure_one()
        order = self.provider_id._pagarme_make_request(
            f"orders/{self.pagarme_order_id}", method="GET"
        )
        self._handle_notification_data(
            "pagarme", {"reference": self.reference, "order": order}
        )
        return self

    def _pagarme_get_card_authentication(self, tds_result):
        """The `authentication` of the credit card, from the answer of the 3DS
        library, or None when the charge goes without it.

        :param dict tds_result: `tds_server_trans_id`, `trans_status` and
            `challenge_canceled` of the library.
        :raise ValidationError: If the payer failed or gave up the authentication,
            or the provider requires it and it did not give liability shift.
        """
        self.ensure_one()
        mode = self.provider_id.pagarme_3ds
        if mode == "off":
            return None
        tds_result = tds_result or {}
        status = tds_result.get("trans_status")
        transaction_id = tds_result.get("tds_server_trans_id")
        if tds_result.get("challenge_canceled") or status in const.TDS_REFUSED:
            raise ValidationError(
                _("Pagar.me: The card authentication was not completed.")
            )
        if mode == "required":
            if status not in const.TDS_LIABILITY_SHIFT or not transaction_id:
                raise ValidationError(
                    _("Pagar.me: The card must be authenticated (3D Secure).")
                )
        if status not in const.TDS_AUTHENTICATED or not transaction_id:
            return None  # Unavailable: charged without authentication.
        return {
            "type": "threed_secure",
            "threed_secure": {"mpi": "pagarme", "transaction_id": transaction_id},
        }

    # === NOTIFICATION ===#

    def _get_tx_from_notification_data(self, provider_code, notification_data):
        tx = super()._get_tx_from_notification_data(provider_code, notification_data)
        if provider_code != "pagarme" or len(tx) == 1:
            return tx
        domain = [("provider_code", "=", "pagarme")]
        reference = notification_data.get("reference")
        order = notification_data.get("order") or {}
        if reference:
            tx = self.search([*domain, ("reference", "=", reference)])
        elif order.get("id"):
            tx = self.search(
                [
                    *domain,
                    ("pagarme_order_id", "=", order["id"]),
                    ("operation", "!=", "refund"),
                ]
            )
        if not tx:
            raise ValidationError(
                _("Pagar.me: No transaction found matching the notification.")
            )
        return tx

    def _process_notification_data(self, notification_data):
        super()._process_notification_data(notification_data)
        if self.provider_code != "pagarme":
            return
        charge = self._pagarme_get_charge(notification_data)
        if not charge:
            order = notification_data.get("order") or {}
            self._pagarme_process_order_without_charge(order)
            return
        last = charge.get("last_transaction") or {}
        if self.operation == "refund":
            self._pagarme_process_refund(charge, last)
            return
        order = notification_data.get("order") or {}
        values = {"provider_reference": charge.get("id")}
        if order.get("id"):
            values["pagarme_order_id"] = order["id"]
        values.update(self._pagarme_get_card_values(charge, last))
        self.write({key: value for key, value in values.items() if value})
        self._pagarme_record_charge_instructions(last)
        self._pagarme_set_state(charge, last)
        self._pagarme_sync_refunds(charge)

    def _pagarme_get_charge(self, notification_data):
        """The charge the notification is about: given as such (capture, void,
        refund) or the one of the order that is ours."""
        charge = notification_data.get("charge") or notification_data.get("refund")
        if charge:
            return charge
        charges = (notification_data.get("order") or {}).get("charges") or []
        if self.provider_reference:
            for candidate in charges:
                if candidate.get("id") == self.provider_reference:
                    return candidate
        return charges[0] if charges else {}

    def _pagarme_process_order_without_charge(self, order):
        status = order.get("status")
        if status == "canceled":
            self._set_canceled()
        elif status == "failed":
            self._set_error(_("Pagar.me: The order failed."))
        else:
            _logger.warning(
                "Pagar.me order without charge for transaction %s:\n%s",
                self.reference,
                pprint.pformat(order.get("status")),
            )
            raise ValidationError(_("Pagar.me: The order has no charge."))

    def _pagarme_get_card_values(self, charge, last):
        """NSU, authorization, brand, installments and what was charged."""
        self.ensure_one()
        if last.get("transaction_type") != "credit_card":
            return {}
        values = {
            "acquirer_reference": last.get("acquirer_nsu"),
            "authorization_code": last.get("acquirer_auth_code"),
        }
        installments = last.get("installments")
        if isinstance(installments, int) and installments >= 1:
            values["installments"] = installments
        brand = ((last.get("card") or {}).get("brand") or "").lower()
        if brand in const.BRAND_CODES:
            method = self.env["payment.method"].search(
                [("code", "=", const.BRAND_CODES[brand]), ("is_primary", "=", False)],
                limit=1,
            )
            values["card_brand_id"] = method.id
        charged = charge.get("amount")
        if charged:
            charged = self.currency_id.round(charged / 100)
            if self.currency_id.compare_amounts(charged, self.amount) > 0:
                # The payer paid the interest of the installments, on top.
                values.update(
                    {
                        "amount_charged": charged,
                        "installment_interest_amount": self.currency_id.round(
                            charged - self.amount
                        ),
                        "installment_interest_bearer": "customer",
                        "installment_interest_charged_by": "provider",
                    }
                )
        return values

    def _pagarme_record_charge_instructions(self, last):
        """The Pix code or the boleto of the charge, for the payer to see."""
        self.ensure_one()
        kind = last.get("transaction_type", "").lower()
        if kind == "pix" and last.get("qr_code"):
            self._l10n_br_set_pix(
                last["qr_code"], txid=last.get("id"), expiration=last.get("expires_at")
            )
        elif kind == "boleto" and last.get("line"):
            pdf = None
            if last.get("pdf") and not self.boleto_pdf:
                pdf = self.provider_id._pagarme_fetch_pdf(last["pdf"])
            self._l10n_br_set_boleto(
                last["line"],
                barcode=self._pagarme_barcode_from_line(last["line"]),
                our_number=last.get("nosso_numero"),
                due_date=(last.get("due_at") or "")[:10] or None,
                pdf=pdf,
            )

    @staticmethod
    def _pagarme_barcode_from_line(digitable_line):
        """The 44 digits of the barcode, from the 47 of a bank boleto line;
        Pagar.me answers `barcode` as the URL of an image."""
        line = "".join(c for c in digitable_line or "" if c.isdigit())
        if len(line) != 47:
            return None
        return (
            line[0:4] + line[32] + line[33:47] + line[4:9] + line[10:20] + line[21:31]
        )

    def _pagarme_set_state(self, charge, last):
        status = charge.get("status")
        message = self._pagarme_get_failure_message(charge, last)
        if status in const.STATUS_MAPPING["done"]:
            self._set_done()
        elif status in const.STATUS_MAPPING["pending"]:
            if (
                self._pagarme_get_kind() == "credit_card"
                and last.get("status") in const.AUTHORIZED_STATUSES
            ):
                self._set_authorized()
            else:
                self._set_pending()
        elif status in const.STATUS_MAPPING["canceled"]:
            self._set_canceled()
        elif status in const.STATUS_MAPPING["error"]:
            self._set_error(message)
        elif status == "chargedback":
            self._pagarme_log_chargeback()
        else:
            _logger.warning(
                "Pagar.me charge with unknown status %s for transaction %s",
                status,
                self.reference,
            )
            self._set_error(_("Received data with invalid charge status: %s", status))

    def _pagarme_get_failure_message(self, charge, last):
        message = last.get("acquirer_message") or ""
        errors = (last.get("gateway_response") or {}).get("errors") or []
        details = [
            error.get("message", "") for error in errors if isinstance(error, dict)
        ]
        text = "; ".join(filter(None, [message, *details]))
        return text or _("The payment was not authorized.")

    def _pagarme_log_chargeback(self):
        """A chargeback of a paid transaction is for the accountant to settle."""
        self.ensure_one()
        self._log_message_on_linked_documents(
            _(
                "Pagar.me reported a chargeback of the transaction %(reference)s.",
                reference=self.reference,
            )
        )
        if self.state != "done":
            self._set_error(
                _("Pagar.me: Chargeback."),
                extra_allowed_states=("pending", "authorized"),
            )

    def _pagarme_process_refund(self, charge, last):
        status = last.get("status")
        self.provider_reference = charge.get("id") or self.provider_reference
        if status in REFUND_DONE or charge.get("status") == "canceled":
            self._set_done()
            # Nobody browses the portal for a refund: post-process it right away.
            self.env.ref("payment.cron_post_process_payment_tx")._trigger()
        elif status in REFUND_ERROR:
            self._set_error(
                _(
                    "The refund did not go through. Check the Pagar.me dashboard "
                    "and settle any accounting discrepancy."
                ),
                extra_allowed_states=("done",),
            )
        else:
            self._set_pending()

    def _pagarme_sync_refunds(self, charge):
        """A refund made at the Pagar.me dashboard becomes a refund transaction."""
        self.ensure_one()
        if self.state != "done" or self.operation == "refund":
            return
        canceled = self.currency_id.round((charge.get("canceled_amount") or 0) / 100)
        known = sum(
            self.env["payment.transaction"]
            .search(
                [("source_transaction_id", "=", self.id), ("operation", "=", "refund")]
            )
            .mapped(lambda tx: -tx.amount)
        )
        missing = self.currency_id.round(min(canceled, self.amount_charged) - known)
        if self.currency_id.compare_amounts(missing, 0.0) <= 0:
            return
        refund_tx = self._create_child_transaction(missing, is_refund=True)
        refund_tx._set_done()
        self.env.ref("payment.cron_post_process_payment_tx")._trigger()

    # === REQUESTS ===#

    def _send_refund_request(self, amount_to_refund=None):
        refund_tx = super()._send_refund_request(amount_to_refund=amount_to_refund)
        if self.provider_code != "pagarme":
            return refund_tx
        amount = amount_to_refund or self.amount
        payload = None
        full = self.currency_id.compare_amounts(amount, self.amount) == 0
        if not (full and self.amount_charged > self.amount):
            # A full refund with interest cancels the whole charge, interest included.
            payload = {"amount": self._l10n_br_payment_amount_cents(amount)}
        charge = self.provider_id._pagarme_make_request(
            f"charges/{self.provider_reference}", payload, method="DELETE"
        )
        refund_tx._handle_notification_data(
            "pagarme", {"reference": refund_tx.reference, "refund": charge}
        )
        return refund_tx

    def _send_capture_request(self, amount_to_capture=None):
        child_capture_tx = super()._send_capture_request(
            amount_to_capture=amount_to_capture
        )
        if self.provider_code != "pagarme":
            return child_capture_tx
        charge = self.provider_id._pagarme_make_request(
            f"charges/{self.provider_reference}/capture", {}
        )
        self._handle_notification_data(
            "pagarme", {"reference": self.reference, "charge": charge}
        )
        return child_capture_tx

    def _send_void_request(self, amount_to_void=None):
        child_void_tx = super()._send_void_request(amount_to_void=amount_to_void)
        if self.provider_code != "pagarme":
            return child_void_tx
        charge = self.provider_id._pagarme_make_request(
            f"charges/{self.provider_reference}", method="DELETE"
        )
        self._handle_notification_data(
            "pagarme", {"reference": self.reference, "charge": charge}
        )
        return child_void_tx
