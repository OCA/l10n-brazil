# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64
from datetime import timedelta
from unittest import mock

from odoo import fields
from odoo.exceptions import UserError
from odoo.tests.common import TransactionCase

CLIENT_PATH = (
    "odoo.addons.l10n_br_delivery_correios.models.delivery_carrier.CorreiosClient"
)
B64_PDF = base64.b64encode(b"%PDF-1.4 test").decode()


class TestDeliveryCorreios(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.product = cls.env["product.product"].create(
            {"name": "Correios Freight Test", "type": "service"}
        )
        cls.carrier = cls.env["delivery.carrier"].create(
            {
                "name": "Correios Test",
                "delivery_type": "correios",
                "product_id": cls.product.id,
                "correios_environment": "homologacao",
                "correios_usuario": "user",
                "correios_codigo_acesso": "code",
                "correios_cartao_postagem": "0000000000",
                "correios_servico": "03220",
            }
        )
        # Fixtures for picking-based flows.
        cls.out_type = cls.env.ref("stock.picking_type_out")
        cls.src = cls.env.ref("stock.stock_location_stock")
        cls.dest = cls.env.ref("stock.stock_location_customers")
        cls.goods = cls.env["product.product"].create(
            {"name": "Widget", "type": "consu", "weight": 0.5, "list_price": 10.0}
        )
        cls.recipient = cls.env["res.partner"].create(
            {
                "name": "Recipient Co",
                "zip": "20040-002",
                "street_name": "Avenida Rio Branco",
                "street_number": "1",
                "city": "Rio de Janeiro",
            }
        )
        # Sender ZIP (company and, if any, warehouse partner) must be valid.
        cls.env.company.partner_id.write({"zip": "01310100"})
        wh_partner = cls.out_type.warehouse_id.partner_id
        if wh_partner:
            wh_partner.write({"zip": "01310100"})

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    def _make_picking(self, carrier=None, with_move=True):
        picking = self.env["stock.picking"].create(
            {
                "picking_type_id": self.out_type.id,
                "location_id": self.src.id,
                "location_dest_id": self.dest.id,
                "partner_id": self.recipient.id,
                "carrier_id": carrier.id if carrier else False,
            }
        )
        if with_move:
            self.env["stock.move"].create(
                {
                    "name": self.goods.name,
                    "product_id": self.goods.id,
                    "product_uom_qty": 2,
                    "product_uom": self.goods.uom_id.id,
                    "location_id": self.src.id,
                    "location_dest_id": self.dest.id,
                    "picking_id": picking.id,
                }
            )
        return picking

    def _mock_client(self):
        """Return a patch context whose client instance is pre-configured
        with a valid authentication."""
        patcher = mock.patch(CLIENT_PATH)
        client_cls = patcher.start()
        self.addCleanup(patcher.stop)
        inst = client_cls.return_value
        inst.token = "tok"
        inst.authenticate.return_value = {
            "token": "tok",
            "expiraEm": "2099-01-01T00:00:00",
            "cartaoPostagem": {},
        }
        return inst

    # ------------------------------------------------------------------
    # Configuration / integration level
    # ------------------------------------------------------------------
    def test_create_forces_rate_level(self):
        """Correios carrier must never auto-ship on validation."""
        self.assertEqual(self.carrier.integration_level, "rate")

    # ------------------------------------------------------------------
    # Pure helpers
    # ------------------------------------------------------------------
    def test_parse_price(self):
        parse = self.carrier._correios_parse_price
        self.assertEqual(parse("25,90"), 25.90)
        self.assertEqual(parse("1.234,56"), 1234.56)
        self.assertEqual(parse(""), 0.0)

    def test_weight_grams_default_and_minimum(self):
        # Zero weight falls back to the carrier default (0.3 kg).
        self.assertEqual(self.carrier._correios_get_weight_grams(0), 300)
        self.assertEqual(self.carrier._correios_get_weight_grams(2.5), 2500)
        # Never below 1 gram.
        self.carrier.correios_default_weight = 0.0
        self.assertEqual(self.carrier._correios_get_weight_grams(0), 300)

    def test_dimensions_minimum_clamp(self):
        self.carrier.write(
            {
                "correios_default_length": 5,
                "correios_default_width": 5,
                "correios_default_height": 1,
            }
        )
        self.assertEqual(self.carrier._correios_get_dimensions(), (16, 11, 2))

    def test_tracking_link(self):
        picking = self._make_picking(self.carrier, with_move=False)
        picking.carrier_tracking_ref = "OBJ999BR"
        link = self.carrier.correios_get_tracking_link(picking)
        self.assertIn("OBJ999BR", link)
        self.assertIn("rastreamento.correios.com.br", link)

    # ------------------------------------------------------------------
    # Service selection
    # ------------------------------------------------------------------
    def test_service_selection_fallback(self):
        """Without synchronized services, a sensible fallback is returned."""
        self.env["correios.service"].search([]).unlink()
        selection = self.env["delivery.carrier"]._get_correios_service_selection()
        codes = dict(selection)
        self.assertIn("03220", codes)
        self.assertIn("03298", codes)

    def test_service_selection_deduplicates_codes(self):
        self.env["correios.service"].search([]).unlink()
        self.env["correios.service"].create(
            {"codigo": "03220", "descricao": "A", "cartao": "CARD1"}
        )
        self.env["correios.service"].create(
            {"codigo": "03220", "descricao": "B", "cartao": "CARD2"}
        )
        selection = self.env["delivery.carrier"]._get_correios_service_selection()
        codes = [code for code, _label in selection]
        self.assertEqual(codes.count("03220"), 1)

    def test_correios_service_compute_name(self):
        service = self.env["correios.service"].create(
            {"codigo": "03220", "descricao": "SEDEX CONTRATO AG"}
        )
        self.assertEqual(service.name, "03220 - SEDEX CONTRATO AG")

    # ------------------------------------------------------------------
    # Partner payload
    # ------------------------------------------------------------------
    def test_partner_payload_invalid_zip(self):
        partner = self.env["res.partner"].create({"name": "Bad ZIP", "zip": "123"})
        with self.assertRaises(UserError):
            self.carrier._correios_partner_payload(partner)

    def test_partner_payload_ok(self):
        partner = self.env["res.partner"].create(
            {
                "name": "Good Partner",
                "zip": "01310-100",
                "street_name": "Avenida Paulista",
                "street_number": "1000",
                "city": "São Paulo",
            }
        )
        payload = self.carrier._correios_partner_payload(partner)
        self.assertEqual(payload["endereco"]["cep"], "01310100")
        self.assertEqual(payload["endereco"]["logradouro"], "Avenida Paulista")
        self.assertEqual(payload["endereco"]["numero"], "1000")

    def test_partner_payload_mobile_and_cnpj(self):
        partner = self.env["res.partner"].create(
            {
                "name": "Phone Co",
                "zip": "01310-100",
                "street_name": "Rua A",
                "street_number": "10",
                "mobile": "+55 31 99999-8888",
                "vat": "11.222.333/0001-81",
            }
        )
        payload = self.carrier._correios_partner_payload(partner)
        self.assertEqual(payload["cpfCnpj"], "11222333000181")
        self.assertEqual(payload["dddCelular"], "31")
        self.assertEqual(payload["celular"], "999998888")

    def test_partner_payload_landline_no_vat(self):
        partner = self.env["res.partner"].create(
            {
                "name": "Landline Co",
                "zip": "01310-100",
                "street_name": "Rua B",
                "street_number": "20",
                "phone": "3133334444",
            }
        )
        payload = self.carrier._correios_partner_payload(partner)
        self.assertEqual(payload["dddTelefone"], "31")
        self.assertEqual(payload["telefone"], "33334444")
        self.assertNotIn("cpfCnpj", payload)

    # ------------------------------------------------------------------
    # Client / token
    # ------------------------------------------------------------------
    def test_get_client_requires_credentials(self):
        carrier = self.env["delivery.carrier"].create(
            {
                "name": "No creds",
                "delivery_type": "correios",
                "product_id": self.product.id,
            }
        )
        with self.assertRaises(UserError):
            carrier._correios_get_client()

    def test_get_client_authenticates(self):
        with mock.patch(CLIENT_PATH) as client_cls:
            instance = client_cls.return_value
            instance.token = "tok-123"
            instance.authenticate.return_value = {
                "token": "tok-123",
                "expiraEm": "2099-01-01T00:00:00",
                "cartaoPostagem": {"contrato": "9912345678"},
            }
            self.carrier._correios_get_client()
            instance.authenticate.assert_called_once()
        self.assertEqual(self.carrier.correios_token, "tok-123")
        self.assertEqual(self.carrier.correios_contrato, "9912345678")

    def test_get_client_reuses_valid_token(self):
        self.carrier.write(
            {
                "correios_token": "still-valid",
                "correios_token_expiry": fields.Datetime.now() + timedelta(hours=2),
            }
        )
        with mock.patch(CLIENT_PATH) as client_cls:
            instance = client_cls.return_value
            self.carrier._correios_get_client()
            instance.authenticate.assert_not_called()

    def test_get_client_renews_expiring_token(self):
        self.carrier.write(
            {
                "correios_token": "about-to-expire",
                "correios_token_expiry": fields.Datetime.now() + timedelta(minutes=10),
            }
        )
        with mock.patch(CLIENT_PATH) as client_cls:
            instance = client_cls.return_value
            instance.token = "new-token"
            instance.authenticate.return_value = {
                "token": "new-token",
                "expiraEm": "2099-01-01T00:00:00",
                "cartaoPostagem": {},
            }
            self.carrier._correios_get_client()
            instance.authenticate.assert_called_once()

    def test_test_connection(self):
        inst = self._mock_client()
        result = self.carrier.action_correios_test_connection()
        inst.authenticate.assert_called_once()
        self.assertEqual(result["tag"], "display_notification")

    # ------------------------------------------------------------------
    # Service synchronization
    # ------------------------------------------------------------------
    def test_sync_services_creates_records(self):
        self.env["correios.service"].search([]).unlink()
        inst = self._mock_client()
        inst.authenticate.return_value = {
            "token": "tok",
            "cnpj": "12345678000199",
            "cartaoPostagem": {"contrato": "9912345678"},
        }
        inst.list_services.return_value = [
            {"codigo": "03220", "descricao": "SEDEX", "descSegmento": "AG"},
            {"codigo": "03298", "descricao": "PAC"},
        ]
        self.carrier.action_correios_sync_services()
        services = self.env["correios.service"].search(
            [("cartao", "=", self.carrier.correios_cartao_postagem)]
        )
        self.assertEqual(set(services.mapped("codigo")), {"03220", "03298"})
        self.assertEqual(self.carrier.correios_contrato, "9912345678")

    def test_sync_services_missing_contract_raises(self):
        inst = self._mock_client()
        inst.authenticate.return_value = {"cnpj": "", "cartaoPostagem": {}}
        with self.assertRaises(UserError):
            self.carrier.action_correios_sync_services()

    # ------------------------------------------------------------------
    # Rate shipment
    # ------------------------------------------------------------------
    def test_rate_shipment(self):
        order = mock.MagicMock()
        order.warehouse_id.partner_id.zip = "01310-100"
        order.company_id.partner_id.zip = "01310-100"
        order.partner_shipping_id.zip = "20040-002"
        order.order_line = []
        order.amount_untaxed = 100.0
        order._get_estimated_weight.return_value = 1.0
        with mock.patch(CLIENT_PATH) as client_cls:
            instance = client_cls.return_value
            instance.token = "tok"
            instance.authenticate.return_value = {
                "token": "tok",
                "expiraEm": "2099-01-01T00:00:00",
                "cartaoPostagem": {},
            }
            instance.get_price.return_value = {"pcFinal": "27,90"}
            instance.get_deadline.return_value = {"prazoEntrega": "3"}
            result = self.carrier.correios_rate_shipment(order)
        self.assertTrue(result["success"])
        self.assertEqual(result["price"], 27.90)
        self.assertIn("3", result["warning_message"])

    def test_rate_shipment_invalid_destination(self):
        order = mock.MagicMock()
        order.warehouse_id.partner_id.zip = "01310-100"
        order.partner_shipping_id.zip = "123"
        order.order_line = []
        with mock.patch(CLIENT_PATH) as client_cls:
            instance = client_cls.return_value
            instance.token = "tok"
            instance.authenticate.return_value = {
                "token": "tok",
                "expiraEm": "2099-01-01T00:00:00",
                "cartaoPostagem": {},
            }
            result = self.carrier.correios_rate_shipment(order)
        self.assertFalse(result["success"])

    def test_rate_shipment_price_error(self):
        order = mock.MagicMock()
        order.warehouse_id.partner_id.zip = "01310-100"
        order.partner_shipping_id.zip = "20040-002"
        order.order_line = []
        order.amount_untaxed = 0.0
        order._get_estimated_weight.return_value = 1.0
        inst = self._mock_client()
        inst.get_price.side_effect = UserError("price failed")
        result = self.carrier.correios_rate_shipment(order)
        self.assertFalse(result["success"])
        self.assertIn("price failed", result["error_message"])

    # ------------------------------------------------------------------
    # Send shipping (pre-posting) / cancel
    # ------------------------------------------------------------------
    def test_send_shipping_no_package(self):
        picking = self._make_picking(self.carrier)
        inst = self._mock_client()
        inst.create_prepostagem.return_value = {"id": "PP1", "codigoObjeto": "OBJ123BR"}
        inst.request_label.return_value = {"idRecibo": "R1"}
        inst.download_label.return_value = {"dados": B64_PDF, "nome": "label.pdf"}
        with mock.patch("time.sleep"):
            res = self.carrier.correios_send_shipping(picking)
        self.assertEqual(picking.carrier_tracking_ref, "OBJ123BR")
        self.assertEqual(picking.correios_prepostagem_id, "PP1")
        self.assertTrue(picking.correios_label_attachment_id)
        self.assertEqual(res[0]["tracking_number"], "OBJ123BR")
        # No cost reported here (keeps the quoted price; avoids no-op real cost).
        self.assertEqual(res[0]["exact_price"], 0.0)

    def test_send_shipping_label_pending(self):
        picking = self._make_picking(self.carrier)
        inst = self._mock_client()
        inst.create_prepostagem.return_value = {"id": "PP2", "codigoObjeto": "OBJ222BR"}
        inst.request_label.return_value = {"idRecibo": "R2"}
        # Label never ready -> no attachment, but tracking is still set.
        inst.download_label.return_value = {}
        with mock.patch("time.sleep"):
            self.carrier.correios_send_shipping(picking)
        self.assertEqual(picking.carrier_tracking_ref, "OBJ222BR")
        self.assertFalse(picking.correios_label_attachment_id)

    def test_send_shipping_no_declarable_items(self):
        picking = self._make_picking(self.carrier, with_move=False)
        self._mock_client()
        with self.assertRaises(UserError):
            self.carrier.correios_send_shipping(picking)

    def test_cancel_shipment(self):
        picking = self._make_picking(self.carrier)
        picking.write(
            {"correios_prepostagem_id": "PP9", "carrier_tracking_ref": "OBJ9BR"}
        )
        inst = self._mock_client()
        self.carrier.correios_cancel_shipment(picking)
        inst.cancel_prepostagem.assert_called_with("PP9")
        self.assertFalse(picking.carrier_tracking_ref)
        self.assertFalse(picking.correios_prepostagem_id)

    # ------------------------------------------------------------------
    # stock.picking guard rails
    # ------------------------------------------------------------------
    def test_generate_prepostagem_requires_correios_carrier(self):
        picking = self._make_picking(carrier=None, with_move=False)
        with self.assertRaises(UserError):
            picking.action_correios_generate_prepostagem()

    def test_generate_prepostagem_blocks_when_already_sent(self):
        picking = self._make_picking(self.carrier, with_move=False)
        picking.carrier_tracking_ref = "OBJ1BR"
        with self.assertRaises(UserError):
            picking.action_correios_generate_prepostagem()

    def test_generate_prepostagem_opens_wizard(self):
        picking = self._make_picking(self.carrier)
        action = picking.action_correios_generate_prepostagem()
        self.assertEqual(action["res_model"], "correios.prepostagem.wizard")
        self.assertEqual(action["context"]["correios_picking_ids"], picking.ids)

    def test_download_label_requires_tracking(self):
        picking = self._make_picking(self.carrier, with_move=False)
        with self.assertRaises(UserError):
            picking.action_correios_download_label()

    def test_unit_price_falls_back_to_list_price(self):
        picking = self._make_picking(self.carrier, with_move=False)
        self.assertEqual(picking._correios_unit_price(self.goods), 10.0)

    def test_declared_value_uses_demand_quantity(self):
        picking = self._make_picking(self.carrier)
        # 2 units * list price 10.0
        self.assertEqual(picking._correios_declared_value(), 20.0)

    # ------------------------------------------------------------------
    # Declared-value additional service (never derived from a code prefix)
    # ------------------------------------------------------------------
    def test_servico_adicional_vd_from_record(self):
        self.env["correios.service"].search([]).unlink()
        self.env["correios.service"].create(
            {"codigo": "03220", "descricao": "SEDEX", "servico_adicional_vd": "019"}
        )
        self.assertEqual(self.carrier._correios_servico_adicional_vd("03220"), "019")

    def test_servico_adicional_vd_pac_is_not_sedex(self):
        """03298 (PAC) starts with '032' like SEDEX, but must take 064, not
        019 - the bug of deriving the code from the prefix."""
        self.env["correios.service"].search([]).unlink()
        self.env["correios.service"].create(
            {"codigo": "03298", "descricao": "PAC", "servico_adicional_vd": "064"}
        )
        self.assertEqual(self.carrier._correios_servico_adicional_vd("03298"), "064")

    def test_servico_adicional_vd_fallback_map(self):
        """Without a service record, the static map still returns the right
        code for the well-known PAC contract product."""
        self.env["correios.service"].search([]).unlink()
        self.assertEqual(self.carrier._correios_servico_adicional_vd("03298"), "064")

    def test_servico_adicional_vd_unknown_raises(self):
        self.env["correios.service"].search([]).unlink()
        with self.assertRaises(UserError):
            self.carrier._correios_servico_adicional_vd("99999")

    def test_prepostagem_declared_value_uses_pac_code(self):
        self.env["correios.service"].search([]).unlink()
        pac_carrier = self.env["delivery.carrier"].create(
            {
                "name": "Correios PAC Test",
                "delivery_type": "correios",
                "product_id": self.product.id,
                "correios_usuario": "user",
                "correios_codigo_acesso": "code",
                "correios_cartao_postagem": "0000000000",
                "correios_servico": "03298",
                "correios_declarar_valor": True,
            }
        )
        picking = self._make_picking(pac_carrier)
        picking.correios_declarar_valor = True
        payload = pac_carrier._correios_prepare_prepostagem(picking)
        self.assertEqual(
            payload["servicosAdicionais"][0]["codigoServicoAdicional"], "064"
        )

    # ------------------------------------------------------------------
    # Wizard
    # ------------------------------------------------------------------
    def test_wizard_default_get(self):
        picking = self._make_picking(self.carrier)
        wizard = (
            self.env["correios.prepostagem.wizard"]
            .with_context(correios_picking_ids=picking.ids)
            .create({})
        )
        self.assertEqual(wizard.picking_ids, picking)
        self.assertEqual(len(wizard.line_ids), 1)
        self.assertEqual(wizard.codigo_servico, "03220")
        self.assertEqual(wizard.line_ids.valor_declarado, 20.0)

    def test_wizard_action_generate(self):
        picking = self._make_picking(self.carrier)
        wizard = (
            self.env["correios.prepostagem.wizard"]
            .with_context(correios_picking_ids=picking.ids)
            .create({})
        )
        wizard.write({"codigo_servico": "03298", "contratar_seguro": True})
        with mock.patch.object(
            type(picking), "send_to_shipper", return_value=True
        ) as send:
            wizard.action_generate()
            send.assert_called_once()
        self.assertEqual(picking.correios_service_code, "03298")
        self.assertTrue(picking.correios_declarar_valor)

    def test_wizard_action_generate_without_lines(self):
        wizard = self.env["correios.prepostagem.wizard"].create({})
        with self.assertRaises(UserError):
            wizard.action_generate()
