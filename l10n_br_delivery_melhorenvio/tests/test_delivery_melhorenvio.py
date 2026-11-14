# Copyright 2026 KMEE
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from unittest.mock import patch

import requests

from odoo import Command
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import HttpCase, tagged
from odoo.tests.common import TransactionCase
from odoo.tools import mute_logger

ACCOUNT_MODEL = "odoo.addons.l10n_br_delivery_melhorenvio.models.melhorenvio_account"
REQUEST = ACCOUNT_MODEL + ".requests.request"
POST = ACCOUNT_MODEL + ".requests.post"
ORDER_ID = "a3384a21-3252-433d-af0b-8761c182f59d"

SERVICES = [
    {"id": 1, "name": "PAC", "company": {"id": 1, "name": "Correios"}},
    {"id": 2, "name": "SEDEX", "company": {"id": 1, "name": "Correios"}},
    {"id": 3, "name": ".Package", "company": {"id": 2, "name": "Jadlog"}},
]

QUOTE = [
    {
        "id": 1,
        "name": "PAC",
        "price": "21.50",
        "custom_price": "18.40",
        "delivery_time": 6,
        "custom_delivery_time": 5,
    },
    {"id": 2, "name": "SEDEX", "error": "Transportadora não atende este trecho."},
]


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def json(self):
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def endpoint(call):
    return call.args[1].rsplit("/", 1)[-1]


class TestDeliveryMelhorEnvio(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.account = cls.env["melhorenvio.account"].create(
            {
                "name": "Loja",
                "token": "A-TOKEN",
                "client_id": "TEST-APP",
                "client_secret": "S3CRET",
                "contact_email": "suporte@example.com",
            }
        )
        with patch(REQUEST, return_value=FakeResponse(SERVICES)) as request:
            cls.account.action_sync_services()
        cls.sync_headers = request.call_args.kwargs["headers"]
        services = cls.account.carrier_ids
        cls.pac, cls.sedex, cls.package = (
            services.filtered(lambda c, s=service: c.melhorenvio_service_id == s)
            for service in (1, 2, 3)
        )
        brazil = cls.env.ref("base.br")
        cls.partner = cls.env["res.partner"].create(
            {
                "name": "Cliente",
                "zip": "83824-505",
                "vat": "129.527.629-10",
                "street_name": "Avenida Rio Branco",
                "street_number": "100",
                "city": "Rio de Janeiro",
                "state_id": cls.env.ref("base.state_br_rj").id,
                "country_id": brazil.id,
                "phone": "(21) 99999-0000",
            }
        )
        cls.product = cls.env["product.product"].create(
            {"name": "Kit", "type": "consu", "weight": 0.436, "list_price": 914.40}
        )
        cls.order = cls.env["sale.order"].create(
            {
                "partner_id": cls.partner.id,
                "order_line": [
                    (0, 0, {"product_id": cls.product.id, "product_uom_qty": 1})
                ],
            }
        )
        cls.order.warehouse_id.partner_id.write(
            {
                "zip": "01130-010",
                "vat": "86.643.372/0001-51",
                "street_name": "Avenida Paulista",
                "street_number": "1",
                "city": "São Paulo",
                "state_id": cls.env.ref("base.state_br_sp").id,
                "country_id": brazil.id,
            }
        )

    def _from_brl(self, amount):
        """Melhor Envio answers in reais; Odoo keeps the currency of the
        company."""
        company = self.env.company
        return self.pac._melhorenvio_brl(
            amount, company.currency_id, company, inverse=True
        )

    def test_sync_services(self):
        self.assertNotIn("Authorization", self.sync_headers)
        self.assertEqual(len(self.account.carrier_ids), 3)
        self.assertEqual(self.pac.name, "Correios PAC")
        self.assertEqual(self.pac.integration_level, "rate")
        self.assertFalse(self.pac.company_id)
        with patch(REQUEST, return_value=FakeResponse(SERVICES)):
            self.account.action_sync_services()
        self.assertEqual(len(self.account.carrier_ids), 3)

    def test_sync_services_of_two_companies(self):
        """The delivery product has no company and is shared by the accounts:
        the delivery methods have a company only when the account is given a
        product of its company."""
        company = self.env["res.company"].create({"name": "Filial"})
        other = self.account.copy({"name": "Filial", "company_id": company.id})
        self.assertEqual(other.product_id, self.account.product_id)
        self.assertFalse(other.product_id.company_id)
        with patch(REQUEST, return_value=FakeResponse(SERVICES)):
            other.action_sync_services()
        self.assertEqual(len(other.carrier_ids), 3)
        self.assertFalse(other.carrier_ids.company_id)
        self.assertEqual(len(self.account.carrier_ids), 3)
        self.assertFalse(self.account.carrier_ids.company_id)
        # A delivery method without company is offered everywhere, and only
        # works with the account of the company of the order.
        with patch(REQUEST) as request:
            rate = other.carrier_ids[0].melhorenvio_rate_shipment(self.order)
        request.assert_not_called()
        self.assertIn("another company", rate["error_message"])
        other.carrier_ids.unlink()
        other.product_id = self.account.product_id.copy({"company_id": company.id})
        with patch(REQUEST, return_value=FakeResponse(SERVICES)):
            other.action_sync_services()
        self.assertEqual(other.carrier_ids.company_id, company)
        with self.assertRaisesRegex(ValidationError, "different companies"):
            other.carrier_ids[0].melhorenvio_account_id = self.account

    def test_rate_shipment(self):
        with patch(REQUEST, return_value=FakeResponse(QUOTE)) as request:
            rate = self.pac.melhorenvio_rate_shipment(self.order)
        self.assertTrue(rate["success"])
        self.assertAlmostEqual(rate["price"], self._from_brl(18.40))
        self.assertIn("5", rate["warning_message"])
        url, kwargs = request.call_args.args[1], request.call_args.kwargs
        self.assertTrue(url.startswith("https://sandbox.melhorenvio.com.br"))
        self.assertEqual(kwargs["headers"]["Authorization"], "Bearer A-TOKEN")
        self.assertEqual(kwargs["headers"]["User-Agent"], "Odoo (suporte@example.com)")
        payload = kwargs["json"]
        self.assertEqual(payload["from"]["postal_code"], "01130010")
        self.assertEqual(payload["to"]["postal_code"], "83824505")
        self.assertEqual(payload["products"][0]["weight"], self.product.weight)
        self.assertEqual(payload["services"], "1")

    def test_rate_shipment_as_salesman(self):
        """The salesman cannot read the account, and still gets the quote."""
        salesman = self.env["res.users"].create(
            {
                "name": "Vendedor",
                "login": "vendedor-melhorenvio",
                "groups_id": [
                    Command.set(
                        [
                            self.env.ref("base.group_user").id,
                            self.env.ref("sales_team.group_sale_salesman").id,
                        ]
                    )
                ],
            }
        )
        self.order.user_id = salesman
        with self.assertRaises(AccessError):
            self.account.with_user(salesman).token  # noqa: B018
        with patch(REQUEST, return_value=FakeResponse(QUOTE)):
            rate = self.pac.with_user(salesman).rate_shipment(
                self.order.with_user(salesman)
            )
        self.assertTrue(rate["success"])
        self.assertAlmostEqual(rate["price"], self._from_brl(18.40))

    def test_rate_shipment_in_another_currency(self):
        """Amounts go to Melhor Envio in reais and come back in the currency
        of the company."""
        brl = self.env.ref("base.BRL")
        company = self.env.company
        currencies = self.env.ref("base.USD") + self.env.ref("base.EUR")
        other = (currencies - company.currency_id)[0]
        (brl + other).active = True
        self.env["res.currency.rate"].create(
            [
                {"currency_id": brl.id, "rate": 5.0, "name": "2020-01-01"},
                {"currency_id": other.id, "rate": 0.8, "name": "2020-01-01"},
            ]
        )
        self.order.pricelist_id = self.env["product.pricelist"].create(
            {"name": other.name, "currency_id": other.id}
        )
        self.order._recompute_prices()
        self.assertEqual(self.order.currency_id, other)
        with patch(REQUEST, return_value=FakeResponse(QUOTE)) as request:
            rate = self.pac.melhorenvio_rate_shipment(self.order)
        today = self.order.date_order
        total = sum(self.order.order_line.mapped("price_total"))
        insured = request.call_args.kwargs["json"]["products"][0]["insurance_value"]
        self.assertAlmostEqual(
            insured, other._convert(total, brl, company, today, round=False), 2
        )
        self.assertAlmostEqual(
            rate["price"],
            brl._convert(18.40, company.currency_id, company, today, round=False),
        )
        self.assertEqual(self.pac._melhorenvio_brl(10.0, brl, company), 10.0)

    def test_rate_shipment_weight_in_the_unit_of_the_product(self):
        self.order.order_line.product_uom = self.env.ref("uom.product_uom_dozen")
        with patch(REQUEST, return_value=FakeResponse(QUOTE)) as request:
            self.pac.melhorenvio_rate_shipment(self.order)
        weight = request.call_args.kwargs["json"]["products"][0]["weight"]
        self.assertAlmostEqual(weight, 12 * self.product.weight)

    def test_rate_shipment_errors(self):
        invalid = {
            "message": "The given data was invalid.",
            "errors": {"to.postal_code": ["O campo to.postal code é obrigatório."]},
        }
        cases = [
            (self.sedex, FakeResponse(QUOTE), "trecho"),
            (self.pac, FakeResponse({}, 401), "401"),
            (self.pac, FakeResponse({"message": "Invalid data."}, 422), "Invalid"),
            (self.pac, FakeResponse(invalid, 422), "obrigatório"),
            (self.pac, FakeResponse([{"id": 1, "price": None}]), "unavailable"),
            (self.pac, FakeResponse([{"id": 1, "price": "1.234,56"}]), "unavailable"),
        ]
        for carrier, answer, message in cases:
            with patch(REQUEST, return_value=answer):
                rate = carrier.melhorenvio_rate_shipment(self.order)
            self.assertFalse(rate["success"])
            self.assertIn(message, rate["error_message"])
        unsynchronized = self.pac.copy({"melhorenvio_service_id": 0})
        rate = unsynchronized.melhorenvio_rate_shipment(self.order)
        self.assertIn("Synchronize", rate["error_message"])
        self.partner.zip = False
        rate = self.pac.melhorenvio_rate_shipment(self.order)
        self.assertIn("ZIP", rate["error_message"])

    @mute_logger(ACCOUNT_MODEL)
    def test_request_errors(self):
        with patch(REQUEST, side_effect=requests.RequestException("down")):
            with self.assertRaisesRegex(UserError, "could not be reached"):
                self.account._request("GET", "/api/v2/me/shipment/services")
        self.account.token = False
        with self.assertRaisesRegex(UserError, "Authorize"):
            self.account._request("POST", "/api/v2/me/shipment/calculate")

    def _picking(self):
        self.order.carrier_id = self.package
        self.order.action_confirm()
        return self.order.picking_ids

    def _label_answers(self, tracking=None):
        return [
            FakeResponse({"id": ORDER_ID, "protocol": "ORD-1", "status": "pending"}),
            FakeResponse(
                {
                    "purchase": {
                        "total": 18.98,
                        "orders": [
                            {"id": ORDER_ID, "price": 18.98, "status": "released"}
                        ],
                    }
                }
            ),
            FakeResponse({ORDER_ID: {"status": True}}),
            FakeResponse({"url": "https://sandbox.melhorenvio.com.br/imprimir/X"}),
            FakeResponse({ORDER_ID: {"status": "released", "tracking": tracking}}),
            # no code at the tracking endpoint yet: the order is read
            FakeResponse({"id": ORDER_ID, "self_tracking": None}),
        ]

    def test_buy_label(self):
        picking = self._picking()
        with patch(REQUEST, side_effect=self._label_answers()) as request:
            picking.action_melhorenvio_buy_label()
        self.assertEqual(picking.melhorenvio_order_id, ORDER_ID)
        self.assertEqual(picking.melhorenvio_protocol, "ORD-1")
        self.assertEqual(picking.melhorenvio_status, "released")
        self.assertAlmostEqual(picking.carrier_price, self._from_brl(18.98))
        self.assertEqual(picking.delivery_state, "shipping_recorded_in_carrier")
        self.assertEqual(
            picking.action_melhorenvio_print_label()["url"],
            "https://sandbox.melhorenvio.com.br/imprimir/X",
        )
        self.assertEqual(
            [endpoint(call) for call in request.call_args_list],
            ["cart", "checkout", "generate", "print", "tracking", ORDER_ID],
        )
        cart = request.call_args_list[0].kwargs["json"]
        self.assertEqual(cart["service"], 3)
        self.assertEqual(cart["from"]["company_document"], "86643372000151")
        self.assertEqual(cart["from"]["address"], "Avenida Paulista")
        self.assertEqual(cart["to"]["document"], "12952762910")
        self.assertEqual(cart["to"]["number"], "100")
        self.assertEqual(cart["to"]["phone"], "21999990000")
        self.assertEqual(cart["products"][0]["quantity"], "1")
        self.assertTrue(cart["options"]["non_commercial"])
        self.assertEqual(cart["options"]["tags"][0]["tag"], picking.name)

    def test_buy_label_with_invoice_key(self):
        picking = self._picking()
        key = "35261186643372000151550010000000011000000010"
        with patch.object(
            type(self.package), "_melhorenvio_invoice_key", return_value=key
        ):
            cart = self.package._melhorenvio_cart_payload(picking)
        self.assertFalse(cart["options"]["non_commercial"])
        self.assertEqual(cart["options"]["invoice"], {"key": key})

    def test_buy_label_resumes_without_paying_twice(self):
        picking = self._picking()
        answers = self._label_answers()
        refused = FakeResponse({"message": "Saldo insuficiente"}, 422)
        with patch(REQUEST, side_effect=[answers[0], refused]):
            picking.action_melhorenvio_buy_label()
        self.assertEqual(picking.melhorenvio_order_id, ORDER_ID)
        self.assertEqual(picking.melhorenvio_status, "pending")
        self.assertIn("Saldo insuficiente", picking.message_ids[0].body)
        # The retry reads the order and pays the same cart entry.
        pending = FakeResponse({"id": ORDER_ID, "status": "pending"})
        with patch(REQUEST, side_effect=[pending, *answers[1:]]) as request:
            picking.action_melhorenvio_buy_label()
        self.assertEqual(
            [endpoint(call) for call in request.call_args_list][:3],
            [ORDER_ID, "checkout", "generate"],
        )
        # Paid at Melhor Envio but not stored here: no second checkout.
        picking.write({"melhorenvio_status": "pending", "melhorenvio_label_url": False})
        released = FakeResponse({"id": ORDER_ID, "status": "released", "price": 18.98})
        with patch(REQUEST, side_effect=[released, *answers[2:]]) as request:
            picking.action_melhorenvio_buy_label()
        self.assertNotIn("checkout", [endpoint(c) for c in request.call_args_list])
        self.assertAlmostEqual(picking.carrier_price, self._from_brl(18.98))
        self.assertTrue(picking.melhorenvio_label_url)

    def test_buy_label_price_from_the_purchase_total(self):
        picking = self._picking()
        answers = self._label_answers()
        answers[1] = FakeResponse({"purchase": {"total": 20.0}})
        with patch(REQUEST, side_effect=answers):
            picking.action_melhorenvio_buy_label()
        self.assertEqual(picking.melhorenvio_status, "released")
        self.assertAlmostEqual(picking.carrier_price, self._from_brl(20.0))

    def _delivery_without_sale_order(self):
        warehouse = self.order.warehouse_id
        locations = {
            "location_id": warehouse.lot_stock_id.id,
            "location_dest_id": self.env.ref("stock.stock_location_customers").id,
        }
        picking = self.env["stock.picking"].create(
            {
                **locations,
                "partner_id": self.partner.id,
                "picking_type_id": warehouse.out_type_id.id,
                "carrier_id": self.package.id,
            }
        )
        self.env["stock.move"].create(
            [
                {
                    **locations,
                    "name": self.product.name,
                    "product_id": self.product.id,
                    "product_uom": self.product.uom_id.id,
                    "product_uom_qty": quantity,
                    "picking_id": picking.id,
                }
                for quantity in (2, 0)
            ]
        )
        return picking

    def test_buy_label_of_a_delivery_without_sale_order(self):
        self.package.melhorenvio_agency_id = 42
        picking = self._delivery_without_sale_order()
        cart = self.package._melhorenvio_cart_payload(picking)
        self.assertEqual(cart["agency"], 42)
        self.assertEqual(len(cart["products"]), 1)
        self.assertEqual(cart["products"][0]["quantity"], "2")
        price = self.package._melhorenvio_brl(
            self.product.lst_price, self.product.currency_id, self.env.company
        )
        self.assertEqual(cart["products"][0]["unitary_value"], f"{price:.2f}")
        picking.move_ids.filtered("product_uom_qty").unlink()
        with self.assertRaisesRegex(UserError, "no product"):
            self.package._melhorenvio_cart_payload(picking)

    def test_delivery_without_label(self):
        picking = self._delivery_without_sale_order()
        self.assertFalse(self.package.melhorenvio_get_tracking_link(picking))
        with patch(REQUEST) as request:
            picking.tracking_state_update()
        request.assert_not_called()
        with self.assertRaisesRegex(UserError, "label first"):
            picking.action_melhorenvio_print_label()
        picking.carrier_id = False
        with self.assertRaisesRegex(UserError, "not shipped through"):
            picking.action_melhorenvio_buy_label()

    def test_rate_shipment_setup_errors(self):
        orphan = self.pac.copy({"melhorenvio_account_id": False})
        rate = orphan.melhorenvio_rate_shipment(self.order)
        self.assertIn("account", rate["error_message"])
        with patch(REQUEST, return_value=FakeResponse(QUOTE[0])):
            rate = self.pac.melhorenvio_rate_shipment(self.order)
        self.assertTrue(rate["success"])
        self.order.warehouse_id.partner_id.zip = False
        rate = self.pac.melhorenvio_rate_shipment(self.order)
        self.assertIn("warehouse", rate["error_message"])

    @mute_logger(ACCOUNT_MODEL)
    def test_account_errors(self):
        with patch(REQUEST, return_value=FakeResponse([])):
            with self.assertRaisesRegex(UserError, "no shipping service"):
                self.account.action_sync_services()
        with patch(REQUEST, return_value=FakeResponse(["refused"], 400)):
            with self.assertRaisesRegex(UserError, "HTTP 400"):
                self.account._request("GET", "/api/v2/me/shipment/services")
        unreadable = FakeResponse(ValueError("not JSON"), 502)
        with patch(REQUEST, return_value=unreadable):
            with self.assertRaisesRegex(UserError, "unreadable"):
                self.account._request("GET", "/api/v2/me/shipment/services")
        with patch(POST, side_effect=requests.RequestException("down")):
            with self.assertRaisesRegex(UserError, "could not be reached"):
                self.account._exchange_token(
                    {"grant_type": "authorization_code", "code": "X"}
                )
        self.account.client_secret = False
        with self.assertRaisesRegex(UserError, "Client ID"):
            self.account.action_authorize()

    def test_buy_label_missing_document(self):
        picking = self._picking()
        self.partner.vat = False
        with self.assertRaisesRegex(UserError, "CPF"):
            picking.action_melhorenvio_buy_label()

    def test_tracking_update_and_cancel(self):
        picking = self._picking()
        with patch(REQUEST, side_effect=self._label_answers(tracking="JD9")):
            result = self.package.melhorenvio_send_shipping(picking)
        self.assertAlmostEqual(result[0]["exact_price"], self._from_brl(18.98))
        self.assertEqual(result[0]["tracking_number"], "JD9")
        picking.carrier_tracking_ref = "JD9"
        posted = FakeResponse({ORDER_ID: {"status": "posted", "tracking": "JD123BR"}})
        with patch(REQUEST, return_value=posted):
            picking.tracking_state_update()
        self.assertEqual(picking.carrier_tracking_ref, "JD123BR")
        self.assertEqual(picking.delivery_state, "in_transit")
        self.assertIn("JD123BR", self.package.melhorenvio_get_tracking_link(picking))
        answers = [
            FakeResponse({ORDER_ID: {"status": "delivered", "tracking": None}}),
            FakeResponse({"id": ORDER_ID, "self_tracking": "ME26006NLF4BR"}),
        ]
        with patch(REQUEST, side_effect=answers):
            picking.tracking_state_update()
        self.assertEqual(picking.delivery_state, "customer_delivered")
        self.assertEqual(picking.carrier_tracking_ref, "ME26006NLF4BR")
        refused = FakeResponse({ORDER_ID: {"canceled": False}})
        with patch(REQUEST, return_value=refused):
            with self.assertRaisesRegex(UserError, "did not cancel"):
                self.package.melhorenvio_cancel_shipment(picking)
        self.assertEqual(picking.delivery_state, "customer_delivered")
        canceled = FakeResponse({ORDER_ID: {"canceled": True}})
        with patch(REQUEST, return_value=canceled) as request:
            self.package.melhorenvio_cancel_shipment(picking)
        self.assertEqual(request.call_args.kwargs["json"]["order"]["id"], ORDER_ID)
        self.assertEqual(picking.delivery_state, "canceled_shipment")

    def test_validation_and_scheduled_tracking(self):
        """Validating the delivery buys nothing and records no carrier
        state; the scheduled action of delivery_state follows the label."""
        picking = self._picking()
        picking.move_ids.quantity = 1
        with patch(REQUEST) as request:
            picking.button_validate()
        request.assert_not_called()
        self.assertEqual(picking.state, "done")
        self.assertFalse(picking.delivery_state)
        self.assertFalse(picking.carrier_tracking_ref)
        with patch(REQUEST, side_effect=self._label_answers(tracking="JD9")):
            picking.action_melhorenvio_buy_label()
        self.assertEqual(picking.delivery_state, "shipping_recorded_in_carrier")
        self.assertFalse(picking.date_shipped)
        shipment = {
            "status": "delivered",
            "tracking": "JD9",
            "posted_at": "2026-11-17 13:55:05",
            "delivered_at": "2026-11-19 23:30:00",
        }
        with patch(REQUEST, return_value=FakeResponse({ORDER_ID: shipment})):
            self.env["stock.picking"]._update_delivery_state()
        self.assertEqual(picking.delivery_state, "customer_delivered")
        self.assertEqual(picking.tracking_json, shipment)
        self.assertEqual(str(picking.date_shipped), "2026-11-17")
        # 23:30 in Brasilia is 02:30 UTC of the next day.
        self.assertEqual(str(picking.date_delivered), "2026-11-20 02:30:00")

    def test_oauth_authorize_and_exchange(self):
        self.account.write(
            {"redirect_uri": "https://odoo.example.com/cb", "token": False}
        )
        action = self.account.action_authorize()
        self.assertIn("sandbox.melhorenvio.com.br/oauth/authorize", action["url"])
        self.assertIn("client_id=TEST-APP", action["url"])
        self.assertIn(self.account.oauth_state, action["url"])
        answer = FakeResponse(
            {"access_token": "NEW", "refresh_token": "REF", "expires_in": 2592000}
        )
        with patch(POST, return_value=answer) as post:
            self.account._exchange_token(
                {"grant_type": "authorization_code", "code": "C0DE"}
            )
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["code"], "C0DE")
        self.assertEqual(payload["client_secret"], "S3CRET")
        self.assertEqual(payload["redirect_uri"], "https://odoo.example.com/cb")
        self.assertEqual(self.account.token, "NEW")
        self.assertFalse(self.account.oauth_state)
        self.assertTrue(self.account.token_expiry)

    def test_oauth_refresh_and_refusal(self):
        self.account.write(
            {"refresh_token": "REF", "token_expiry": "2020-01-01 00:00:00"}
        )
        answer = FakeResponse(
            {"access_token": "FRESH", "refresh_token": "REF2", "expires_in": 2592000}
        )
        with patch(POST, return_value=answer) as post:
            headers = self.account._headers()
        self.assertEqual(post.call_args.kwargs["json"]["grant_type"], "refresh_token")
        self.assertEqual(headers["Authorization"], "Bearer FRESH")
        refused = FakeResponse({"error": "invalid_grant", "message": "Bad code"}, 400)
        with patch(POST, return_value=refused):
            with self.assertRaisesRegex(UserError, "Bad code"):
                self.account._exchange_token(
                    {"grant_type": "authorization_code", "code": "X"}
                )


@tagged("post_install", "-at_install")
class TestMelhorEnvioOAuthCallback(HttpCase):
    def test_callback_stores_the_token(self):
        account = self.env["melhorenvio.account"].create(
            {
                "name": "Loja",
                "client_id": "TEST-APP",
                "client_secret": "S3CRET",
                "contact_email": "suporte@example.com",
                "oauth_state": "STATE",
            }
        )
        self.authenticate("admin", "admin")
        answer = FakeResponse({"access_token": "NEW", "expires_in": 2592000})
        with patch(POST, return_value=answer):
            response = self.url_open(
                "/melhorenvio/oauth/callback?code=C0DE&state=STATE",
                allow_redirects=False,
            )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(account.token, "NEW")

    @mute_logger("odoo.http")
    def test_callback_refusals(self):
        account = self.env["melhorenvio.account"].create(
            {
                "name": "Loja",
                "client_id": "TEST-APP",
                "client_secret": "S3CRET",
                "contact_email": "suporte@example.com",
                "oauth_state": "STATE",
            }
        )
        self.env["res.users"].create(
            {
                "name": "Estoque",
                "login": "estoque-melhorenvio",
                "password": "estoque-melhorenvio",
                "groups_id": [Command.set([self.env.ref("base.group_user").id])],
            }
        )
        callback = "/melhorenvio/oauth/callback"
        with patch(POST) as post:
            self.authenticate("estoque-melhorenvio", "estoque-melhorenvio")
            refused = [self.url_open(f"{callback}?code=C0DE&state=STATE")]
            self.authenticate("admin", "admin")
            refused.append(self.url_open(f"{callback}?code=C0DE&state=OTHER"))
            refused.append(self.url_open(f"{callback}?error=denied&state=STATE"))
        post.assert_not_called()
        for response in refused:
            self.assertGreaterEqual(response.status_code, 400)
        self.assertFalse(account.token)
