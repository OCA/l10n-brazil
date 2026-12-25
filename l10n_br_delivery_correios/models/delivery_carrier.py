# Copyright 2026 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import logging
import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from .correios_api import CorreiosClient

_logger = logging.getLogger(__name__)

# Fallback declared-value additional-service code, used only when the
# correios.service record does not carry it. Limited to the two contract
# products the module ships with; any other product must configure the code
# on its correios.service record. Never derive it from the product code
# prefix: 03298 (PAC) also starts with "032" like 03220 (SEDEX), but they
# take different codes.
CORREIOS_VD_ADICIONAL = {
    "03220": "019",  # SEDEX CONTRATO AG
    "03298": "064",  # PAC CONTRATO AG
}


def _digits(value):
    return re.sub(r"\D", "", value or "")


class DeliveryCarrier(models.Model):
    _inherit = "delivery.carrier"

    delivery_type = fields.Selection(
        selection_add=[("correios", "Correios")],
        ondelete={"correios": lambda recs: recs.write({"delivery_type": "fixed"})},
    )

    # ------------------------------------------------------------------
    # Credentials / configuration
    # ------------------------------------------------------------------
    correios_environment = fields.Selection(
        selection=[
            ("homologacao", "Sandbox"),
            ("producao", "Production"),
        ],
        string="Environment",
        default="homologacao",
    )
    correios_usuario = fields.Char(
        string="User (Meu Correios)",
        copy=False,
        groups="stock.group_stock_manager",
        help="Meu Correios portal user / idCorreios.",
    )
    correios_codigo_acesso = fields.Char(
        string="API Access Code",
        copy=False,
        groups="stock.group_stock_manager",
        help="Access code generated in CWS (Correios Web Services), menu "
        "'Gestão de acesso a APIs'. It is not the Meu Correios password. "
        "Stored as a credential: readable only by Inventory managers.",
    )
    correios_cartao_postagem = fields.Char(
        string="Posting Card",
        copy=False,
        groups="stock.group_stock_manager",
        help="Number of the posting card linked to the contract.",
    )
    correios_contrato = fields.Char(
        string="Contract",
        readonly=True,
        copy=False,
        groups="stock.group_stock_manager",
        help="Filled in automatically when synchronizing with Correios. "
        "Contract data: readable only by Inventory managers.",
    )
    correios_dr = fields.Char(
        string="Regional Directory (DR)",
        copy=False,
        groups="stock.group_stock_manager",
        help="Regional Directory code (nuDR) of the contract. Required by the "
        "Price API when quoting under the contract (nuContrato). Contract "
        "data: readable only by Inventory managers.",
    )
    correios_servico = fields.Selection(
        selection="_get_correios_service_selection",
        string="Service",
        help="Contract service. Use the 'Synchronize Services' button to fetch "
        "the services enabled on the card dynamically.",
    )
    correios_formato = fields.Selection(
        selection=[
            ("1", "Envelope"),
            ("2", "Package/Box"),
            ("3", "Roll/Cylinder"),
        ],
        string="Object Format",
        default="2",
    )
    correios_tipo_rotulo = fields.Selection(
        selection=[("P", "Standard"), ("R", "Reduced")],
        string="Label Type",
        default="P",
    )
    correios_formato_rotulo = fields.Selection(
        selection=[("ET", "Label"), ("A4", "A4 Sheet")],
        string="Print Format",
        default="ET",
    )
    correios_declarar_valor = fields.Boolean(
        string="Declare Value",
        help="Includes the Declared Value additional service based on the "
        "value of the goods.",
    )
    # Default dimensions (cm) used when the package has no dimensions.
    correios_default_length = fields.Integer(string="Default Length (cm)", default=20)
    correios_default_width = fields.Integer(string="Default Width (cm)", default=15)
    correios_default_height = fields.Integer(string="Default Height (cm)", default=10)
    correios_default_weight = fields.Float(
        string="Minimum Weight (kg)",
        default=0.3,
        help="Weight used when the computed weight is zero.",
    )

    # Token cache
    correios_token = fields.Char(readonly=True, copy=False)
    correios_token_expiry = fields.Datetime(readonly=True, copy=False)
    correios_id_correios = fields.Char(
        string="Correios ID",
        readonly=True,
        copy=False,
        help="Identifier returned on authentication, used to generate labels.",
    )

    @api.model
    def _get_correios_service_selection(self):
        services = (
            self.env["correios.service"]
            .sudo()
            .search(
                [
                    "|",
                    ("company_id", "=", False),
                    ("company_id", "in", self.env.companies.ids),
                ],
                order="codigo",
            )
        )
        # Deduplicate by code: duplicate records may exist (e.g. a sync with
        # different cards/companies). The selection cannot have repeated keys,
        # otherwise the OWL UI breaks with "duplicate key in t-foreach".
        options, seen = [], set()
        for service in services:
            if service.codigo and service.codigo not in seen:
                seen.add(service.codigo)
                options.append((service.codigo, service.name))
        return options or [
            ("03220", "SEDEX CONTRATO AG (03220)"),
            ("03298", "PAC CONTRATO AG (03298)"),
        ]

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------
    @api.model_create_multi
    def create(self, vals_list):
        # Correios: pre-posting is NEVER automatic on validation (button only).
        # Force integration_level='rate' (the core only auto-ships with
        # 'rate_and_ship').
        records = super().create(vals_list)
        correios = records.filtered(
            lambda c: c.delivery_type == "correios" and c.integration_level != "rate"
        )
        if correios:
            correios.integration_level = "rate"
        return records

    def _correios_servico_adicional_vd(self, servico):
        """Declared-value additional-service code for a product code.

        Taken from the correios.service record (``servico_adicional_vd``) and,
        as a fallback, from a static map of well-known contract products. It
        is never derived from the product code prefix. Raises when it cannot
        be resolved, so a wrong insurance code is never sent to Correios.
        """
        self.ensure_one()
        service = (
            self.env["correios.service"]
            .sudo()
            .search(
                [
                    ("codigo", "=", servico),
                    "|",
                    ("company_id", "=", False),
                    ("company_id", "in", self.env.companies.ids),
                ],
                limit=1,
            )
        )
        codigo = service.servico_adicional_vd or CORREIOS_VD_ADICIONAL.get(servico)
        if not codigo:
            raise UserError(
                _(
                    "The declared-value additional-service code for Correios "
                    "service %s is not configured. Set it on the Correios "
                    "Service record (field 'Declared-Value Additional "
                    "Service')."
                )
                % servico
            )
        return codigo

    def _correios_get_client(self):
        self.ensure_one()
        # sudo: the credentials are readable only by Inventory managers, but
        # a salesperson quoting or a stock user shipping must reach them.
        carrier = self.sudo()
        if not (
            carrier.correios_usuario
            and carrier.correios_codigo_acesso
            and carrier.correios_cartao_postagem
        ):
            raise UserError(
                _(
                    "Set the user, access code and posting card of Correios on "
                    "the delivery method '%s'."
                )
                % carrier.display_name
            )

        client = CorreiosClient(
            carrier.correios_usuario,
            carrier.correios_codigo_acesso,
            carrier.correios_cartao_postagem,
            carrier.correios_environment,
            token=carrier.correios_token,
        )
        # Reuse a valid token; renew when less than 30 min remain.
        now = fields.Datetime.now()
        if (
            not carrier.correios_token
            or not carrier.correios_token_expiry
            or (carrier.correios_token_expiry - now).total_seconds() < 1800
        ):
            data = client.authenticate()
            expira = (data.get("expiraEm") or "").replace("T", " ")[:19]
            vals = {"correios_token": client.token}
            if expira:
                vals["correios_token_expiry"] = expira
            cartao = data.get("cartaoPostagem") or {}
            vals["correios_id_correios"] = (
                data.get("idCorreios")
                or cartao.get("idCorreios")
                or carrier.correios_usuario
            )
            if cartao.get("contrato"):
                vals["correios_contrato"] = cartao["contrato"]
            carrier.write(vals)
        return client

    def action_correios_sync_services(self):
        """Dynamic fetch: authenticate on the card and bring the contract
        services, creating/updating ``correios.service`` records."""
        self.ensure_one()
        carrier_su = self.sudo()
        client = CorreiosClient(
            carrier_su.correios_usuario,
            carrier_su.correios_codigo_acesso,
            carrier_su.correios_cartao_postagem,
            self.correios_environment,
        )
        data = client.authenticate()
        cartao = data.get("cartaoPostagem") or {}
        cnpj = data.get("cnpj") or ""
        contrato = cartao.get("contrato") or self.correios_contrato
        if not (cnpj and contrato):
            raise UserError(
                _(
                    "Could not get CNPJ/contract on authentication. Check the "
                    "posting card."
                )
            )
        self.sudo().write(
            {"correios_token": client.token, "correios_contrato": contrato}
        )
        servicos = client.list_services(cnpj, contrato, self.correios_cartao_postagem)
        service_model = self.env["correios.service"].sudo()
        company = self.company_id or self.env.company
        count = 0
        for servico in servicos:
            codigo = servico.get("codigo")
            if not codigo:
                continue
            vals = {
                "codigo": codigo,
                "descricao": servico.get("descricao"),
                "segmento": servico.get("descSegmento") or servico.get("coSegmento"),
                "contrato": contrato,
                "cartao": self.correios_cartao_postagem,
                "company_id": company.id,
            }
            existing = service_model.search(
                [
                    ("codigo", "=", codigo),
                    ("cartao", "=", self.correios_cartao_postagem),
                    ("company_id", "=", company.id),
                ],
                limit=1,
            )
            if existing:
                existing.write(vals)
            else:
                service_model.create(vals)
            count += 1
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Correios"),
                "message": _(
                    "%(count)s service(s) synchronized from contract " "%(contract)s."
                )
                % {"count": count, "contract": contrato},
                "type": "success",
                "sticky": False,
            },
        }

    def _correios_partner_payload(self, partner):
        """Build the sender/recipient block from a res.partner.

        Relies on the Brazilian localization address fields (street_name,
        street_number, district) provided by ``l10n_br_base``.
        """
        cep = _digits(partner.zip)
        if len(cep) != 8:
            raise UserError(
                _("Invalid ZIP code for partner '%s'. Enter an 8-digit ZIP " "code.")
                % partner.display_name
            )

        street_name = partner.street_name or partner.street or ""
        street_number = partner.street_number or "S/N"
        district = partner.district or ""
        if not partner.street_name and partner.street:
            # Try to extract the number from the end of "Rua X, 123".
            match = re.match(r"^(.*?)[,]?\s+(\d+\w*)$", partner.street.strip())
            if match:
                street_name, street_number = match.group(1), match.group(2)

        vals = {
            "nome": (partner.name or "")[:50],
            "endereco": {
                "cep": cep,
                "logradouro": street_name[:50],
                "numero": str(street_number)[:6],
                "complemento": (partner.street2 or "")[:30],
                "bairro": district[:30] or ".",
                "cidade": (partner.city or "")[:30],
                "uf": partner.state_id.code or "",
            },
        }
        vat = _digits(partner.vat)
        if len(vat) in (11, 14):
            vals["cpfCnpj"] = vat
        phone = _digits(partner.mobile or partner.phone)
        # Drop the country code (+55) when present, otherwise the area code
        # would come out as "55".
        if len(phone) in (12, 13) and phone.startswith("55"):
            phone = phone[2:]
        if len(phone) >= 10:
            vals["dddCelular" if partner.mobile else "dddTelefone"] = phone[:2]
            vals["celular" if partner.mobile else "telefone"] = phone[2:11]
        if partner.email:
            vals["email"] = partner.email
        return vals

    def _correios_dimensions_from_package_type(self, package_type):
        """Return (length, width, height) in cm for a stock.package.type.

        Odoo stores package dimensions in mm. Falls back to the carrier
        defaults. The Correios minimums (16/11/2 cm) are enforced as a floor.
        """
        self.ensure_one()
        if package_type and package_type.packaging_length:
            return (
                max(int(package_type.packaging_length / 10), 16),
                max(int(package_type.width / 10), 11),
                max(int(package_type.height / 10), 2),
            )
        return (
            max(self.correios_default_length, 16),
            max(self.correios_default_width, 11),
            max(self.correios_default_height, 2),
        )

    def _correios_get_dimensions(self, picking=None):
        """Return (length, width, height) in cm for a picking (or defaults)."""
        package_type = picking.package_ids[:1].package_type_id if picking else False
        return self._correios_dimensions_from_package_type(package_type)

    def _correios_get_package_dimensions(self, package_type):
        """Dimensions (cm) of a stock.package.type."""
        return self._correios_dimensions_from_package_type(package_type)

    def _correios_get_weight_grams(self, weight_kg):
        weight = weight_kg or self.correios_default_weight or 0.3
        return max(int(weight * 1000), 1)

    @staticmethod
    def _correios_parse_price(value):
        """Convert '25,90' -> 25.90."""
        if not value:
            return 0.0
        return float(str(value).replace(".", "").replace(",", "."))

    # ------------------------------------------------------------------
    # Standard delivery module interface
    # ------------------------------------------------------------------
    def correios_rate_shipment(self, order):
        self.ensure_one()
        client = self._correios_get_client()

        company_partner = order.warehouse_id.partner_id or order.company_id.partner_id
        cep_origem = _digits(company_partner.zip)
        cep_destino = _digits(order.partner_shipping_id.zip)
        if len(cep_origem) != 8:
            return {
                "success": False,
                "price": 0.0,
                "error_message": _(
                    "Invalid origin ZIP code on the warehouse/company address."
                ),
                "warning_message": False,
            }
        if len(cep_destino) != 8:
            return {
                "success": False,
                "price": 0.0,
                "error_message": _("Invalid recipient ZIP code."),
                "warning_message": False,
            }

        # Estimated weight (kg), using the core helper so that quantities are
        # converted to the product reference UoM (a line sold in dozens must
        # not weigh 1/12 of the real weight).
        weight = order._get_estimated_weight()
        length, width, height = self._correios_get_dimensions()

        try:
            valor_declarado = None
            servico_adicional_vd = None
            if self.correios_declarar_valor:
                valor_declarado = order.amount_untaxed
                servico_adicional_vd = self._correios_servico_adicional_vd(
                    self.correios_servico
                )
            result = client.get_price(
                self.correios_servico,
                cep_origem,
                cep_destino,
                self._correios_get_weight_grams(weight),
                length,
                width,
                height,
                formato=self.correios_formato,
                valor_declarado=valor_declarado,
                servico_adicional_vd=servico_adicional_vd,
                nu_contrato=self.sudo().correios_contrato,
                nu_dr=self.sudo().correios_dr,
            )
            price = self._correios_parse_price(result.get("pcFinal"))
        except UserError as exc:
            return {
                "success": False,
                "price": 0.0,
                "error_message": str(exc),
                "warning_message": False,
            }

        warning = False
        try:
            prazo = client.get_deadline(self.correios_servico, cep_origem, cep_destino)
            if prazo.get("prazoEntrega"):
                warning = (
                    _("Estimated delivery time: %s business day(s).")
                    % (prazo["prazoEntrega"])
                )
        except UserError as exc:
            # The delivery time is informative; it does not block the quote.
            _logger.debug("Correios delivery-time lookup failed: %s", exc)

        return {
            "success": True,
            "price": price,
            "error_message": False,
            "warning_message": warning,
        }

    def correios_send_shipping(self, pickings):
        self.ensure_one()
        client = self._correios_get_client()
        res = []
        for picking in pickings:
            packages = picking.move_line_ids.result_package_id
            codes = []
            if packages:
                # One Correios volume per Odoo package.
                for package in packages:
                    payload = self._correios_prepare_prepostagem(
                        picking, package=package
                    )
                    result = client.create_prepostagem(payload)
                    codigo = result.get("codigoObjeto") or ""
                    package.write(
                        {
                            "correios_prepostagem_id": result.get("id"),
                            "correios_codigo_objeto": codigo,
                        }
                    )
                    if codigo:
                        codes.append(codigo)
                # carrier_tracking_ref is a core field consumed by other
                # modules and must hold a single object code; the remaining
                # volumes are tracked on their packages (correios_codigo_objeto).
                picking.carrier_tracking_ref = codes[0] if codes else False
                picking.message_post(
                    body=_(
                        "Correios pre-postings created (%(qty)s volume(s)). "
                        "Tracking: <b>%(codes)s</b>"
                    )
                    % {"qty": len(packages), "codes": ", ".join(codes)}
                )
            else:
                payload = self._correios_prepare_prepostagem(picking)
                result = client.create_prepostagem(payload)
                codigo = result.get("codigoObjeto") or ""
                codes = [codigo] if codigo else []
                picking.write(
                    {
                        "correios_prepostagem_id": result.get("id"),
                        "carrier_tracking_ref": codigo,
                    }
                )
                picking.message_post(
                    body=_("Correios pre-posting created. Tracking code: <b>%s</b>")
                    % (codigo or _("(no tracking)"))
                )

            # Generate and attach the label(s) in a single PDF.
            if codes:
                try:
                    picking._correios_fetch_label(client, codes=codes)
                except UserError as exc:
                    picking.message_post(
                        body=_(
                            "Pre-posting created, but the label could not be "
                            "downloaded yet: %s<br/>Use the <b>Download "
                            "Correios Label</b> button to try again."
                        )
                        % exc
                    )

            # Do not report a cost here: returning the sold price would turn
            # invoice_policy='real' into a no-op and contaminate cost reports.
            # 0.0 leaves the quoted price untouched; a proper cost re-quote is
            # left for the base_delivery_carrier_label follow-up.
            res.append(
                {
                    "exact_price": 0.0,
                    "tracking_number": picking.carrier_tracking_ref or "",
                }
            )
        return res

    def _correios_prepare_prepostagem(self, picking, package=None):
        self.ensure_one()
        sender = (
            picking.picking_type_id.warehouse_id.partner_id
            or picking.company_id.partner_id
        )
        recipient = picking.partner_id
        # Service and format: the generation choice (wizard) overrides the
        # carrier default.
        servico = picking.correios_service_code or self.correios_servico
        formato = picking.correios_formato or self.correios_formato

        if package:
            weight_grams = self._correios_get_weight_grams(
                package.shipping_weight or package.weight
            )
            length, width, height = self._correios_get_package_dimensions(
                package.package_type_id
            )
            lines = picking.move_line_ids.filtered(
                lambda ml: ml.result_package_id == package
            )
            itens = []
            for move_line in lines:
                # Before validation qty_done is 0 -> use the reserved quantity.
                qty = move_line.qty_done or move_line.reserved_uom_qty
                if qty <= 0:
                    continue
                itens.append(
                    {
                        "conteudo": (move_line.product_id.name or "")[:100],
                        "quantidade": str(max(int(round(qty)), 1)),
                        "valor": "%.2f"
                        % (picking._correios_unit_price(move_line.product_id) * qty),
                    }
                )
        else:
            weight_grams = self._correios_get_weight_grams(
                picking.shipping_weight or picking.weight
            )
            length, width, height = self._correios_get_dimensions(picking)
            itens = []
            for move in picking.move_ids:
                # A delivery not validated yet has quantity_done=0 -> use the
                # planned quantity (demand), otherwise the content declaration
                # is empty and Correios rejects it (PPN-347).
                qty = move.quantity_done or move.product_uom_qty
                if qty <= 0:
                    continue
                itens.append(
                    {
                        "conteudo": (move.product_id.name or "")[:100],
                        "quantidade": str(max(int(round(qty)), 1)),
                        "valor": "%.2f"
                        % (picking._correios_unit_price(move.product_id) * qty),
                    }
                )

        if not itens:
            raise UserError(
                _(
                    "Delivery %s has no products with a quantity to declare the "
                    "content to Correios. Check the products/quantities of the "
                    "delivery before generating the pre-posting."
                )
                % picking.display_name
            )

        payload = {
            "codigoServico": servico,
            "remetente": self._correios_partner_payload(sender),
            "destinatario": self._correios_partner_payload(recipient),
            "codigoFormatoObjetoInformado": formato,
            "pesoInformado": str(weight_grams),
            "modalidadePagamento": "2",  # on account (contract)
            "logisticaReversa": "N",
            "cienteObjetoNaoProibido": 1,
        }
        if formato == "2":
            payload.update(
                {
                    "comprimentoInformado": str(length),
                    "larguraInformada": str(width),
                    "alturaInformada": str(height),
                }
            )
        # Validity: the pre-posting API (POST /prepostagem/v1/prepostagens)
        # does NOT accept a validity value - it is computed by Correios
        # (confirmed in the Integration Manual rev.04/2025 and in the
        # Swaggers). picking.correios_validade is only informative/internal
        # control, so it is not included in the payload.

        # Content declaration (required when there is no linked NF-e).
        payload["itensDeclaracaoConteudo"] = itens
        total = sum(float(i["valor"]) for i in itens)
        # Insurance (declared value): per VOLUME. With packages each volume
        # declares the value of its own items (package total); without a
        # package, the value set in the wizard for the delivery is used
        # (fallback: total).
        declarar = picking.correios_declarar_valor
        valor = total if package else (picking.correios_valor_declarado or total)
        if declarar and valor > 0:
            payload["servicosAdicionais"] = [
                {
                    "codigoServicoAdicional": self._correios_servico_adicional_vd(
                        servico
                    ),
                    "valorDeclarado": "%.2f" % valor,
                }
            ]
        return payload

    def correios_cancel_shipment(self, pickings):
        for picking in pickings:
            client = picking.carrier_id._correios_get_client()
            cancelled = []
            packages = picking.move_line_ids.result_package_id.filtered(
                "correios_prepostagem_id"
            )
            for package in packages:
                client.cancel_prepostagem(package.correios_prepostagem_id)
                cancelled.append(
                    package.correios_codigo_objeto or package.correios_prepostagem_id
                )
                package.write(
                    {
                        "correios_prepostagem_id": False,
                        "correios_codigo_objeto": False,
                    }
                )
            if picking.correios_prepostagem_id:
                client.cancel_prepostagem(picking.correios_prepostagem_id)
                cancelled.append(
                    picking.carrier_tracking_ref or picking.correios_prepostagem_id
                )
            if not cancelled:
                # Nothing to cancel: do not post a misleading message nor wipe
                # fields.
                continue
            # The label refers to cancelled objects; drop it.
            picking.correios_label_attachment_id.unlink()
            picking.message_post(
                body=_("Correios pre-posting(s) cancelled: %s")
                % ", ".join(c for c in cancelled if c)
            )
            picking.write(
                {
                    "carrier_tracking_ref": False,
                    "correios_prepostagem_id": False,
                }
            )

    def correios_get_tracking_link(self, picking):
        # Track the main object; the extra volumes are tracked on their
        # packages (correios_codigo_objeto).
        codigo = (picking.carrier_tracking_ref or "").split(",")[0].strip()
        return "https://rastreamento.correios.com.br/app/index.php?objetos=%s" % codigo

    # ------------------------------------------------------------------
    # Connection test button
    # ------------------------------------------------------------------
    def action_correios_test_connection(self):
        self.ensure_one()
        self.write({"correios_token": False, "correios_token_expiry": False})
        self._correios_get_client()
        return {
            "type": "ir.actions.client",
            "tag": "display_notification",
            "params": {
                "title": _("Correios"),
                "message": _("Authentication successful!"),
                "type": "success",
                "sticky": False,
            },
        }
