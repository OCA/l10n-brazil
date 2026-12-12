# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import re
from datetime import datetime

import pytz

from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError

MELHORENVIO_TRACKING_URL = "https://www.melhorrastreio.com.br/rastreio"
# Shipment status at Melhor Envio -> delivery_state of the picking.
MELHORENVIO_DELIVERY_STATES = {
    "pending": "shipping_recorded_in_carrier",
    "released": "shipping_recorded_in_carrier",
    "generated": "shipping_recorded_in_carrier",
    "posted": "in_transit",
    "delivered": "customer_delivered",
    "undelivered": "incident",
    "canceled": "canceled_shipment",
    "expired": "canceled_shipment",
}
# Melhor Envio refuses a quote without weight.
MINIMUM_WEIGHT_KG = 0.05
# The API documentation gives the dates without a time zone; they are read as
# the Brazilian official time.
MELHORENVIO_TZ = pytz.timezone("America/Sao_Paulo")


def _digits(value):
    return re.sub(r"\D", "", value or "")


def _to_float(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _to_datetime(value):
    """Date of the Melhor Envio API as a naive UTC datetime."""
    try:
        local = datetime.strptime(value, "%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return False
    return MELHORENVIO_TZ.localize(local).astimezone(pytz.utc).replace(tzinfo=None)


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    delivery_type = fields.Selection(
        selection_add=[("melhorenvio", "Melhor Envio")],
        ondelete={
            "melhorenvio": lambda records: records.write(
                {"delivery_type": "fixed", "fixed_price": 0}
            )
        },
    )

    melhorenvio_account_id = fields.Many2one(
        "melhorenvio.account",
        string="Melhor Envio Account",
        ondelete="restrict",
    )

    melhorenvio_service_id = fields.Integer(
        string="Melhor Envio Service ID",
        readonly=True,
        help="Filled by the service synchronization.",
    )

    melhorenvio_service_name = fields.Char(string="Melhor Envio Service", readonly=True)

    melhorenvio_company_name = fields.Char(
        string="Melhor Envio Carrier",
        readonly=True,
        help="Carrier that runs this service (e.g. Correios, Jadlog).",
    )

    melhorenvio_agency_id = fields.Integer(
        string="Melhor Envio Agency ID",
        help="Agency where the parcels are dropped, for the carriers that "
        "ask for one (e.g. Jadlog).",
    )

    melhorenvio_package_length = fields.Integer(string="Box Length (cm)", default=20)

    melhorenvio_package_width = fields.Integer(string="Box Width (cm)", default=15)

    melhorenvio_package_height = fields.Integer(string="Box Height (cm)", default=12)

    @api.constrains("melhorenvio_account_id", "company_id")
    def _check_melhorenvio_account_company(self):
        """A delivery method without company (the one of its product) may use
        the account of a company: not a `check_company` field."""
        for carrier in self:
            account = carrier.sudo().melhorenvio_account_id
            if (
                carrier.company_id
                and account
                and account.company_id != carrier.company_id
            ):
                raise ValidationError(
                    self.env._(
                        "The delivery method %(name)s and its Melhor Envio "
                        "account belong to different companies.",
                        name=carrier.name,
                    )
                )

    def _melhorenvio_account(self, company=None):
        """Account of the delivery method. With `company`, the one of the
        order or of the delivery, refuse the account of another company: a
        delivery method without company is offered in all of them."""
        self.ensure_one()
        account = self.sudo().melhorenvio_account_id
        if account and company and account.company_id != company:
            raise UserError(
                self.env._(
                    "The Melhor Envio account %(account)s belongs to another "
                    "company.",
                    account=account.name,
                )
            )
        if not account:
            raise UserError(
                self.env._(
                    "Set the Melhor Envio account of the delivery method %(name)s.",
                    name=self.name,
                )
            )
        if not self.melhorenvio_service_id:
            raise UserError(
                self.env._(
                    "Synchronize the services of the Melhor Envio account first."
                )
            )
        return account

    def _melhorenvio_request(self, method, endpoint, payload=None):
        return self._melhorenvio_account()._request(method, endpoint, payload)

    def _melhorenvio_kg(self, weight):
        """Melhor Envio works in kilograms, whatever the weight unit of the
        database is."""
        unit = self.env[
            "product.template"
        ]._get_weight_uom_id_from_ir_config_parameter()
        return unit._compute_quantity(
            weight, self.env.ref("uom.product_uom_kgm"), round=False
        )

    def _melhorenvio_brl(self, amount, currency, company, inverse=False):
        """Melhor Envio works in reais: convert an amount to BRL, or from
        BRL with `inverse`."""
        brl = self.env.ref("base.BRL")
        if not currency or currency == brl:
            return amount
        source, target = (brl, currency) if inverse else (currency, brl)
        return source._convert(
            amount, target, company, fields.Date.context_today(self), round=False
        )

    # ------------------------------------------------------------------
    # Quotation
    # ------------------------------------------------------------------

    def _melhorenvio_quote_payload(self, order):
        self.ensure_one()
        lines = order.order_line.filtered(
            lambda line: not line.display_type
            and not line.is_delivery
            and line.product_id.type != "service"
        )
        weight = self._melhorenvio_kg(order._get_estimated_weight())
        value = self._melhorenvio_brl(
            sum(lines.mapped("price_total")), order.currency_id, order.company_id
        )
        origin = order.warehouse_id.partner_id or order.company_id.partner_id
        # The order ships in a single box, configured on the delivery method.
        return {
            "from": {"postal_code": _digits(origin.zip)},
            "to": {"postal_code": _digits(order.partner_shipping_id.zip)},
            "products": [
                {
                    "id": order.name,
                    "width": self.melhorenvio_package_width,
                    "height": self.melhorenvio_package_height,
                    "length": self.melhorenvio_package_length,
                    "weight": max(weight, MINIMUM_WEIGHT_KG),
                    "insurance_value": round(value, 2),
                    "quantity": 1,
                }
            ],
            "services": str(self.melhorenvio_service_id),
        }

    def melhorenvio_rate_shipment(self, order):
        self.ensure_one()

        def error(message):
            return {
                "success": False,
                "price": 0.0,
                "error_message": message,
                "warning_message": False,
            }

        payload = self._melhorenvio_quote_payload(order)
        if len(payload["to"]["postal_code"]) != 8:
            return error(self.env._("Set the ZIP code of the delivery address."))
        if len(payload["from"]["postal_code"]) != 8:
            return error(self.env._("Set the ZIP code of the warehouse address."))
        try:
            self._melhorenvio_account(order.company_id)
            result = self._melhorenvio_request(
                "POST", "/api/v2/me/shipment/calculate", payload
            )
        except UserError as user_error:
            return error(str(user_error))
        if isinstance(result, dict):
            result = [result]
        service = next(
            (item for item in result if item.get("id") == self.melhorenvio_service_id),
            {},
        )
        if not service or service.get("error"):
            return error(
                service.get("error")
                or self.env._("Service unavailable for this address.")
            )
        # `custom_*` carry the fees and discounts set on the account.
        price = _to_float(service.get("custom_price"))
        if price is None:
            price = _to_float(service.get("price"))
        if price is None:
            return error(self.env._("Service unavailable for this address."))
        delivery_time = int(
            _to_float(service.get("custom_delivery_time"))
            or _to_float(service.get("delivery_time"))
            or 0
        )
        company = self.company_id or order.company_id
        return {
            "success": True,
            # The core reads the price in the currency of the company.
            "price": self._melhorenvio_brl(
                price, company.currency_id, company, inverse=True
            ),
            "error_message": False,
            "warning_message": delivery_time
            and self.env._(
                "Estimated delivery: %(days)s working day(s).", days=delivery_time
            ),
        }

    # ------------------------------------------------------------------
    # Label
    # ------------------------------------------------------------------

    def _melhorenvio_party(self, partner):
        """Sender or recipient of the label. Melhor Envio wants the CPF in
        `document` and the CNPJ in `company_document`."""
        commercial = partner.commercial_partner_id
        document = _digits(partner.vat or commercial.vat)
        party = {
            "name": (partner.name or commercial.name or "")[:100],
            "phone": _digits(partner.phone or partner.mobile),
            "address": partner.street_name or partner.street or "",
            "number": partner.street_number or "S/N",
            "complement": partner.street2 or "",
            "district": partner.district or "",
            "city": partner.city_id.name or partner.city or "",
            "state_abbr": partner.state_id.code or "",
            "country_id": partner.country_id.code or "BR",
            "postal_code": _digits(partner.zip),
        }
        if len(document) == 14:
            party["company_document"] = document
        elif document:
            party["document"] = document
        missing = [
            label
            for key, label in (
                ("address", self.env._("street")),
                ("city", self.env._("city")),
                ("postal_code", self.env._("ZIP code")),
            )
            if not party[key]
        ]
        if not document:
            missing.append(self.env._("CPF or CNPJ"))
        if missing:
            raise UserError(
                self.env._(
                    "%(partner)s: fill %(fields)s before buying the label.",
                    partner=partner.display_name,
                    fields=", ".join(missing),
                )
            )
        return party

    def _melhorenvio_invoice_key(self, picking):
        """Access key of the authorized NF-e of the delivery, when there is
        one. Without it the shipment goes with a content declaration."""
        invoices = picking.sale_id.invoice_ids.filtered(
            lambda move: move.state == "posted" and move.move_type == "out_invoice"
        )
        for document in invoices.fiscal_document_id:
            key = _digits(document.document_key)
            if (
                len(key) == 44
                and document.document_type == "55"
                and document.state_edoc == "autorizada"
            ):
                return key
        return False

    def _melhorenvio_cart_payload(self, picking):
        self.ensure_one()
        sender = picking.picking_type_id.warehouse_id.partner_id
        products = []
        value = 0.0
        for move in picking.move_ids.filtered(lambda m: m.state != "cancel"):
            quantity = move.quantity or move.product_uom_qty
            if not quantity:
                continue
            # Unit price in the unit of the move, in reais.
            line = move.sale_line_id
            if line:
                price = line.product_uom._compute_price(
                    line.price_reduce_taxinc, move.product_uom
                )
                currency = line.currency_id
            else:
                price = move.product_id.uom_id._compute_price(
                    move.product_id.lst_price, move.product_uom
                )
                currency = move.product_id.currency_id
            price = self._melhorenvio_brl(price, currency, picking.company_id)
            value += price * quantity
            products.append(
                {
                    "name": (move.product_id.name or "")[:100],
                    "quantity": f"{quantity:g}",
                    "unitary_value": f"{price:.2f}",
                }
            )
        if not products:
            raise UserError(
                self.env._("The delivery %(name)s has no product.", name=picking.name)
            )
        options = {
            "insurance_value": round(value, 2),
            "receipt": False,
            "own_hand": False,
            "reverse": False,
            "non_commercial": True,
            "platform": "Odoo",
            "tags": [{"tag": picking.name, "url": None}],
        }
        invoice_key = self._melhorenvio_invoice_key(picking)
        if invoice_key:
            options["non_commercial"] = False
            options["invoice"] = {"key": invoice_key}
        payload = {
            "service": self.melhorenvio_service_id,
            "from": self._melhorenvio_party(sender or picking.company_id.partner_id),
            "to": self._melhorenvio_party(picking.partner_id),
            "products": products,
            "volumes": [
                {
                    "height": self.melhorenvio_package_height,
                    "width": self.melhorenvio_package_width,
                    "length": self.melhorenvio_package_length,
                    "weight": max(
                        self._melhorenvio_kg(picking.shipping_weight or picking.weight),
                        MINIMUM_WEIGHT_KG,
                    ),
                }
            ],
            "options": options,
        }
        if self.melhorenvio_agency_id:
            payload["agency"] = self.melhorenvio_agency_id
        return payload

    def _melhorenvio_label_url(self, picking):
        result = self._melhorenvio_request(
            "POST",
            "/api/v2/me/shipment/print",
            {"mode": "public", "orders": [picking.melhorenvio_order_id]},
        )
        return result.get("url")

    def _melhorenvio_buy_label(self, picking):
        """Cart, checkout (paid with the wallet balance), generation and
        print link.

        Once the cart entry exists, a failing step does not raise: the
        delivery keeps the Melhor Envio order and a new attempt resumes it,
        reading its status at Melhor Envio before paying."""
        self.ensure_one()
        company = picking.company_id
        self._melhorenvio_account(company)

        def exact_price(paid):
            """Melhor Envio charges in reais; the delivery keeps its cost in
            the currency of the company."""
            if paid is None:
                return picking.carrier_price
            return self._melhorenvio_brl(
                paid, company.currency_id, company, inverse=True
            )

        price = None
        if picking.melhorenvio_order_id:
            order = self._melhorenvio_request(
                "GET", f"/api/v2/me/orders/{picking.melhorenvio_order_id}"
            )
            picking.melhorenvio_status = order.get("status")
            price = _to_float(order.get("price"))
        else:
            cart = self._melhorenvio_request(
                "POST", "/api/v2/me/cart", self._melhorenvio_cart_payload(picking)
            )
            picking.write(
                {
                    "melhorenvio_order_id": cart["id"],
                    "melhorenvio_protocol": cart.get("protocol"),
                    "melhorenvio_status": cart.get("status"),
                }
            )
        orders = {"orders": [picking.melhorenvio_order_id]}
        tracking = False
        try:
            if picking.melhorenvio_status == "pending":
                with self.env.cr.savepoint():
                    purchase = self._melhorenvio_request(
                        "POST", "/api/v2/me/shipment/checkout", orders
                    ).get("purchase", {})
                    bought = next(
                        (
                            item
                            for item in purchase.get("orders", [])
                            if item.get("id") == picking.melhorenvio_order_id
                        ),
                        {},
                    )
                    price = _to_float(bought.get("price"))
                    if price is None:
                        price = _to_float(purchase.get("total"))
                    picking.melhorenvio_status = bought.get("status") or "released"
            with self.env.cr.savepoint():
                self._melhorenvio_request(
                    "POST", "/api/v2/me/shipment/generate", orders
                )
                picking.melhorenvio_label_url = self._melhorenvio_label_url(picking)
            tracking = self._melhorenvio_tracking(picking)
        except UserError as error:
            picking.message_post(
                body=self.env._(
                    "The Melhor Envio label is not finished: %(error)s "
                    "Buy it again to resume; a paid label is not paid twice.",
                    error=error,
                )
            )
            return {"exact_price": exact_price(price), "tracking_number": False}
        picking.message_post(
            body=self.env._(
                "Melhor Envio label bought: %(protocol)s, %(service)s, "
                "R$ %(price).2f.",
                protocol=picking.melhorenvio_protocol,
                service=self.name,
                price=price or 0.0,
            )
        )
        return {"exact_price": exact_price(price), "tracking_number": tracking}

    # ------------------------------------------------------------------
    # Shipping and tracking
    # ------------------------------------------------------------------

    def melhorenvio_send_shipping(self, pickings):
        return [self._melhorenvio_buy_label(picking) for picking in pickings]

    def melhorenvio_get_tracking_link(self, picking):
        self.ensure_one()
        if not picking.carrier_tracking_ref:
            return False
        return f"{MELHORENVIO_TRACKING_URL}/{picking.carrier_tracking_ref}"

    def melhorenvio_cancel_shipment(self, pickings):
        for picking in pickings.filtered("melhorenvio_order_id"):
            result = self._melhorenvio_request(
                "POST",
                "/api/v2/me/shipment/cancel",
                {
                    "order": {
                        "id": picking.melhorenvio_order_id,
                        "reason_id": "2",
                        "description": f"Cancelado pelo Odoo ({picking.name})",
                    }
                },
            )
            answer = result.get(picking.melhorenvio_order_id) or {}
            if not answer.get("canceled"):
                raise UserError(
                    self.env._(
                        "Melhor Envio did not cancel the label of %(name)s.",
                        name=picking.name,
                    )
                )
            picking.write(
                {
                    "melhorenvio_status": "canceled",
                    "carrier_tracking_ref": False,
                    "delivery_state": "canceled_shipment",
                }
            )

    def _melhorenvio_tracking(self, picking):
        """Read the shipment at Melhor Envio, store its status and return
        the tracking code (it only exists after the label is generated)."""
        self.ensure_one()
        result = self._melhorenvio_request(
            "POST",
            "/api/v2/me/shipment/tracking",
            {"orders": [picking.melhorenvio_order_id]},
        )
        shipment = (result or {}).get(picking.melhorenvio_order_id) or {}
        status = shipment.get("status")
        if status:
            values = {
                "melhorenvio_status": status,
                "tracking_state": status,
                "tracking_json": shipment,
                "delivery_state": MELHORENVIO_DELIVERY_STATES.get(
                    status, picking.delivery_state
                ),
            }
            if status in ("posted", "delivered") and not picking.date_shipped:
                posted = _to_datetime(shipment.get("posted_at"))
                values["date_shipped"] = (
                    fields.Date.context_today(picking, posted)
                    if posted
                    else fields.Date.context_today(picking)
                )
            if status == "delivered" and not picking.date_delivered:
                values["date_delivered"] = (
                    _to_datetime(shipment.get("delivered_at")) or fields.Datetime.now()
                )
            picking.write(values)
        tracking = shipment.get("tracking")
        if not tracking:
            # The tracking endpoint only shows the code some time after the
            # label is generated; the order shows it at once.
            order = self._melhorenvio_request(
                "GET", f"/api/v2/me/orders/{picking.melhorenvio_order_id}"
            )
            tracking = order.get("tracking") or order.get("self_tracking")
        return tracking or False

    def melhorenvio_tracking_state_update(self, picking):
        self.ensure_one()
        if not picking.melhorenvio_order_id:
            return
        tracking = self._melhorenvio_tracking(picking)
        if tracking and picking.carrier_tracking_ref != tracking:
            picking.carrier_tracking_ref = tracking
