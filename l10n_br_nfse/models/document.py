# Copyright 2019 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import base64
import logging

from erpbrasil.base import misc
from erpbrasil.edoc.provedores.cidades import NFSeFactory
from erpbrasil.transmissao import TransmissaoSOAP
from requests import Session

from odoo import api, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    EVENT_ENV_HML,
    EVENT_ENV_PROD,
    MODELO_FISCAL_NFSE,
    PROCESSADOR_OCA,
    SITUACAO_EDOC_AUTORIZADA,
    SITUACAO_EDOC_CANCELADA,
    TAX_FRAMEWORK_SIMPLES_ALL,
)

from ..constants.currency import CURRENCY_BACEN_CODE
from ..constants.nfse import (
    FOREIGN_TRADE_LINK,
    FOREIGN_TRADE_MODE,
    FOREIGN_TRADE_SUPPORT_PROVIDER,
    FOREIGN_TRADE_SUPPORT_RECIPIENT,
    ISSQN_TO_TRIBUTACAO_ISS,
    NFSE_ENVIRONMENTS,
    OPERATION_NATURE,
    RPS_TYPE,
    TAXATION_SPECIAL_REGIME,
)

_logger = logging.getLogger(__name__)


def filter_processador_edoc_nfse(record):
    if record.processador_edoc == PROCESSADOR_OCA and record.document_type_id.code in [
        MODELO_FISCAL_NFSE,
    ]:
        return True
    return False


class Document(models.Model):
    _inherit = "l10n_br_fiscal.document"

    edoc_error_message = fields.Text(
        readonly=True,
        copy=False,
    )

    rps_number = fields.Char(
        string="RPS Number",
        copy=False,
        index=True,
    )

    rps_type = fields.Selection(
        selection=RPS_TYPE,
        default="1",
    )
    operation_nature = fields.Selection(
        selection=OPERATION_NATURE,
        default=lambda self: self.env.company.operation_nature,
    )
    taxation_special_regime = fields.Selection(
        selection=TAXATION_SPECIAL_REGIME,
        default=lambda self: self.env.company.taxation_special_regime,
    )
    verify_code = fields.Char(
        copy=False,
    )
    nfse_environment = fields.Selection(
        selection=NFSE_ENVIRONMENTS,
        string="NFSe Environment",
        default=lambda self: self.env.company.nfse_environment,
    )

    nfse_foreign_trade_mode = fields.Selection(
        selection=FOREIGN_TRADE_MODE,
        string="Foreign Trade Service Mode",
        default=lambda self: self.env.company.nfse_foreign_trade_mode or "1",
        help="mdPrestacao: used only when the invoice is in foreign currency.",
    )
    nfse_foreign_trade_link = fields.Selection(
        selection=FOREIGN_TRADE_LINK,
        string="Foreign Trade Link",
        default="0",
        help="vincPrest: link between the parties.",
    )
    nfse_foreign_trade_support_provider = fields.Selection(
        selection=FOREIGN_TRADE_SUPPORT_PROVIDER,
        string="Foreign Trade Support (Provider)",
        default="01",
        help="mecAFComexP: support mechanism used by the provider.",
    )
    nfse_foreign_trade_support_recipient = fields.Selection(
        selection=FOREIGN_TRADE_SUPPORT_RECIPIENT,
        string="Foreign Trade Support (Recipient)",
        default="01",
        help="mecAFComexT: support mechanism used by the recipient.",
    )

    civil_construction_code = fields.Char()
    civil_construction_art = fields.Char(
        string="Civil Construction ART",
    )
    nfse_replace_supported = fields.Boolean(
        compute="_compute_nfse_replace_supported",
        help="Technical field: the provider can replace an authorized NFS-e.",
    )
    nfse_replaced_document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document",
        string="Replaces NFS-e",
        copy=False,
        domain="[('company_id', '=', company_id), "
        "('document_type_id', '=', document_type_id), "
        "('state_edoc', '=', 'autorizada')]",
        help="Authorized NFS-e this one replaces: it is sent as a substitution, "
        "and the old NFS-e is cancelled when the substitution is accepted.",
    )

    @api.model
    def _get_document_type_form_views(self):
        views = super()._get_document_type_form_views()
        views[MODELO_FISCAL_NFSE] = "l10n_br_nfse.nfse_document_form_inherit"
        return views

    def _compute_nfse_replace_supported(self):
        """Overridden by the providers that can replace an NFS-e."""
        self.nfse_replace_supported = False

    def action_nfse_replace(self):
        """Draft copy of the invoice (or of the document) that replaces this
        NFS-e, to be corrected and sent."""
        self.ensure_one()
        if (
            not self.nfse_replace_supported
            or self.state_edoc != SITUACAO_EDOC_AUTORIZADA
        ):
            raise UserError(self.env._("Only an authorized NFS-e can be replaced."))
        moves = self.move_ids if "move_ids" in self._fields else []
        if len(moves) > 1:
            raise UserError(
                self.env._(
                    "The NFS-e %(document)s is linked to more than one invoice: "
                    "duplicate the invoice to be corrected and fill Replaces "
                    "NFS-e in its Fiscal Details.",
                    document=self.display_name,
                )
            )
        if moves:
            new = moves.copy()
            new.fiscal_document_id.nfse_replaced_document_id = self
        else:
            # l10n_br_account keeps company, partner, product and quantity in
            # proxy columns, empty in documents created before it was installed
            new = self.copy(
                {
                    "nfse_replaced_document_id": self.id,
                    "company_id": self.company_id.id,
                    "partner_id": self.partner_id.id,
                    "partner_shipping_id": self.partner_shipping_id.id,
                    "document_serie_id": self.document_serie_id.id,
                }
            )
            # the lines are not copied with the document
            for line in self.fiscal_line_ids:
                line.copy(
                    {
                        "document_id": new.id,
                        "product_id": line.product_id.id,
                        "quantity": line.quantity,
                    }
                )
        return {
            "type": "ir.actions.act_window",
            "res_model": new._name,
            "res_id": new.id,
            "view_mode": "form",
            "target": "current",
        }

    def _nfse_check_replaceable(self):
        """Run before sending the substitution the checks that would fail
        when cancelling the old invoice, once the provider has accepted it."""
        self.ensure_one()
        old = self.nfse_replaced_document_id
        if not old or "move_ids" not in old._fields:
            return
        moves = old.move_ids.filtered(lambda move: move.state == "posted")
        if moves:
            moves._check_fiscal_lock_dates()
            moves.line_ids._check_tax_lock_date()
            moves._check_draftable()

    def _nfse_mark_replaced(self, sent_xml, answer_xml):
        """Cancel the replaced NFS-e (and its invoice) after the provider
        accepted the substitution, without calling the provider again."""
        self.ensure_one()
        old = self.nfse_replaced_document_id
        if not old or old.state_edoc != SITUACAO_EDOC_AUTORIZADA:
            return
        old = old.with_context(
            nfse_replaced_xml=(sent_xml, answer_xml, self.authorization_protocol)
        )
        reason = self.env._(
            "Replaced by the NFS-e %(number)s", number=self.document_number
        )
        try:
            with self.env.cr.savepoint():
                old._document_cancel(reason)
        except UserError as error:
            # the provider already replaced it: an error here would roll back
            # the authorization of the new NFS-e, so only the invoice is kept
            old.cancel_reason = reason
            old._change_state(SITUACAO_EDOC_CANCELADA)
            old.message_post(
                body=self.env._(
                    "The NFS-e was replaced, but its invoice could not be "
                    "cancelled: %(error)s",
                    error=error,
                )
            )

    def _nfse_replaced_event(self):
        self.ensure_one()
        sent, answer, protocol = self.env.context["nfse_replaced_xml"]
        self.cancel_event_id = self.event_ids.create_event_save_xml(
            company_id=self.company_id,
            environment=(
                EVENT_ENV_PROD if self.nfse_environment == "1" else EVENT_ENV_HML
            ),
            event_type="2",
            xml_file=sent or answer,
            document_id=self,
        )
        self.cancel_event_id.set_done(
            status_code=4,
            response=self.cancel_reason,
            protocol_date=fields.Datetime.now(),
            protocol_number=protocol,
            file_response_xml=answer,
        )

    def _before_document_cancel(self):
        result = super()._before_document_cancel()
        if self.env.context.get("nfse_replaced_xml"):
            # already cancelled by the provider in the substitution: providers
            # skip their own cancellation when this context key is set
            for record in self.filtered(filter_processador_edoc_nfse):
                if record.state_edoc == SITUACAO_EDOC_AUTORIZADA:
                    record._nfse_replaced_event()
        return result

    def make_pdf(self):
        if not self.filtered(filter_processador_edoc_nfse):
            return super().make_pdf()
        pdf = self.env["ir.actions.report"]._render_qweb_pdf(
            "l10n_br_nfse.report_br_nfse_danfe", self.ids
        )[0]

        if self.document_number:
            filename = "NFS-e-" + self.document_number + ".pdf"
        else:
            filename = "RPS-" + self.rps_number + ".pdf"

        vals_dict = {
            "name": filename,
            "res_model": self._name,
            "res_id": self.id,
            "datas": base64.b64encode(pdf),
            "mimetype": "application/pdf",
            "type": "binary",
        }
        if self.file_report_id:
            self.file_report_id.write(vals_dict)
        else:
            self.file_report_id = self.env["ir.attachment"].create(vals_dict)

    def _processador_erpbrasil_nfse(self):
        certificado = self.company_id._get_br_ecertificate()
        session = Session()
        session.verify = False
        transmissao = TransmissaoSOAP(certificado, session)
        return NFSeFactory(
            transmissao=transmissao,
            ambiente=self.nfse_environment,
            cidade_ibge=int(self.company_id.partner_id.city_id.ibge_code),
            cnpj_prestador=misc.punctuation_rm(self.company_id.partner_id.vat),
            im_prestador=misc.punctuation_rm(
                self.company_id.partner_id.l10n_br_im_code or ""
            ),
        )

    def _document_export(self, pretty_print=True):
        result = super()._document_export()
        for record in self.filtered(filter_processador_edoc_nfse):
            if record.company_id.provedor_nfse:
                edoc = record.serialize()[0]
                processador = record._processador_erpbrasil_nfse()
                if not processador:
                    continue
                xml_file = processador._generateds_to_string_etree(
                    edoc, pretty_print=pretty_print
                )[0]
                event_id = self.event_ids.create_event_save_xml(
                    company_id=self.company_id,
                    environment=(
                        EVENT_ENV_PROD
                        if self.nfse_environment == "1"
                        else EVENT_ENV_HML
                    ),
                    event_type="0",
                    xml_file=xml_file,
                    document_id=self,
                )
                _logger.debug(xml_file)
                record.authorization_event_id = event_id
                record.make_pdf()
        return result

    def _nfse_foreign_currency_rate(self):
        """Return the invoice currency and its rate to the company currency.

        The NFS-e is always issued in the company currency (BRL). When the
        invoice is in another currency, the fiscal values of the document
        still are in the invoice currency (the fiscal line and the invoice
        line are the same record), so they must be converted when the NFS-e
        data is built. l10n_br_nfse does not depend on ``account``: the base
        implementation has no invoice and returns no currency and rate 1.0.
        l10n_br_account_nfse overrides it with the invoice rate.

        :return: tuple (res.currency record, empty when there is nothing to
            convert; float, multiplier from the invoice currency to the
            company currency).
        """
        self.ensure_one()
        return self.env["res.currency"], 1.0

    def _nfse_foreign_trade_data(self):
        """Return the foreign trade data to export, empty if not applicable."""
        self.ensure_one()
        currency, rate = self._nfse_foreign_currency_rate()
        if not currency or rate == 1.0:
            return {}
        original_value = sum(
            line.price_gross for line in self.fiscal_line_ids if line.product_id
        )
        return {
            "moeda_original": currency.name,
            "codigo_moeda": CURRENCY_BACEN_CODE.get(currency.name),
            "valor_servico_moeda_original": round(original_value, 2),
            "taxa_cambio": rate,
            "modo_prestacao": self.nfse_foreign_trade_mode,
            "vinculo_negocio": self.nfse_foreign_trade_link,
            "mecanismo_prestador": self.nfse_foreign_trade_support_provider,
            "mecanismo_tomador": self.nfse_foreign_trade_support_recipient,
        }

    def _prepare_dados_servico(self):
        _currency, rate = self._nfse_foreign_currency_rate()
        lines = self.env["l10n_br_fiscal.document.line"]
        for line in self.fiscal_line_ids:
            if line.product_id:
                lines |= line

        result_line = {}

        valor_servicos = 0
        valor_deducoes = 0
        valor_pis = 0
        valor_pis_retido = 0
        valor_cofins = 0
        valor_cofins_retido = 0
        valor_inss = 0
        valor_inss_retido = 0
        valor_ir = 0
        valor_ir_retido = 0
        valor_csll = 0
        valor_csll_retido = 0
        valor_iss = 0
        valor_iss_retido = 0
        outras_retencoes = 0
        base_calculo = 0
        valor_liquido_nfse = 0
        valor_desconto_incondicionado = 0
        ibs_cbs_base_calculo = 0
        ibs_uf_aliquota = 0
        cbs_aliquota = 0
        ibs_uf_valor = 0
        cbs_valor = 0
        base_calculo_pis = 0
        base_calculo_cofins = 0
        base_calculo_csll = 0
        base_calculo_ir = 0
        base_calculo_inss = 0
        base_calculo_icms = 0

        for line in lines:
            result_line.update(line._prepare_line_service(rate=rate))
            valor_servicos += result_line.get("valor_servicos")
            valor_deducoes += result_line.get("valor_deducoes")
            valor_pis += result_line.get("valor_pis")
            valor_pis_retido += result_line.get("valor_pis_retido")
            valor_cofins += result_line.get("valor_cofins")
            valor_cofins_retido += result_line.get("valor_cofins_retido")
            valor_inss += result_line.get("valor_inss")
            valor_inss_retido += result_line.get("valor_inss_retido")
            valor_ir += result_line.get("valor_ir")
            valor_ir_retido += result_line.get("valor_ir_retido")
            valor_csll += result_line.get("valor_csll")
            valor_csll_retido += result_line.get("valor_csll_retido")
            valor_iss += result_line.get("valor_iss")
            valor_iss_retido += result_line.get("valor_iss_retido")
            outras_retencoes += result_line.get("outras_retencoes")
            base_calculo += result_line.get("base_calculo")
            valor_liquido_nfse += result_line.get("valor_liquido_nfse")
            valor_desconto_incondicionado += result_line.get(
                "valor_desconto_incondicionado"
            )
            ibs_cbs_base_calculo += result_line.get("ibs_cbs_base_calculo")
            ibs_uf_aliquota += result_line.get("ibs_uf_aliquota") or 0
            cbs_aliquota += result_line.get("cbs_aliquota") or 0
            ibs_uf_valor += result_line.get("ibs_uf_valor") or 0
            cbs_valor += result_line.get("cbs_valor") or 0
            situacao_tributaria_pis = result_line.get("situacao_tributaria_pis")
            situacao_tributaria_cofins = result_line.get("situacao_tributaria_cofins")
            base_calculo_pis += result_line.get("base_calculo_pis", 0)
            base_calculo_cofins += result_line.get("base_calculo_cofins", 0)
            base_calculo_csll += result_line.get("base_calculo_csll", 0)
            base_calculo_ir += result_line.get("base_calculo_ir", 0)
            base_calculo_inss += result_line.get("base_calculo_inss", 0)
            base_calculo_icms += result_line.get("base_calculo_icms", 0)
            aliquota_pis = result_line.get("aliquota_pis") or 0
            aliquota_cofins = result_line.get("aliquota_cofins") or 0
            aliquota_csll = result_line.get("aliquota_csll") or 0
            aliquota_ir = result_line.get("aliquota_ir") or 0
            aliquota_inss = result_line.get("aliquota_inss") or 0
            aliquota_icms = result_line.get("aliquota_icms") or 0
            tipo_retencao_pis_cofins = (
                result_line.get("tipo_retencao_pis_cofins") or "2"
            )

        state_id = (
            self.fiscal_line_ids[0].issqn_fg_city_id.state_id
            or self.company_id.partner_id.state_id
        )
        # Approximate tax burden (Lei 12.741/2012) from the IBPT table by NBS,
        # for the layouts that declare IBPT as the source. The layouts without
        # that source use the burden computed from the line taxes instead, see
        # l10n_br_fiscal.document.line._nfse_approximate_tax_burden_from_taxes.
        nbs_id = self.fiscal_line_ids[0].nbs_id
        tax_estimate = nbs_id.tax_estimate_ids.filtered(
            lambda x: x.state_id == state_id
        ).sorted(key=lambda x: x.id, reverse=True)[:1]

        percentual_total_tributos_federais = tax_estimate.federal_taxes_national
        if self.partner_id.country_id.code != "BR":
            percentual_total_tributos_federais = tax_estimate.federal_taxes_import
        percentual_total_tributos_estaduais = tax_estimate.state_taxes
        percentual_total_tributos_municipais = tax_estimate.municipal_taxes

        result = {
            "valor_servicos": valor_servicos,
            "valor_deducoes": valor_deducoes,
            "valor_pis": valor_pis,
            "valor_pis_retido": valor_pis_retido,
            "valor_cofins": valor_cofins,
            "valor_cofins_retido": valor_cofins_retido,
            "valor_inss": valor_inss,
            "valor_inss_retido": valor_inss_retido,
            "valor_ir": valor_ir,
            "valor_ir_retido": valor_ir_retido,
            "valor_csll": valor_csll,
            "valor_csll_retido": valor_csll_retido,
            "iss_retido": "1" if self.fiscal_line_ids[0].issqn_wh_percent else "2",
            "valor_iss": valor_iss,
            "valor_iss_retido": valor_iss_retido,
            "outras_retencoes": outras_retencoes,
            "base_calculo": base_calculo,
            "aliquota": (self.fiscal_line_ids[0].issqn_percent / 100)
            or (self.fiscal_line_ids[0].issqn_wh_percent / 100),
            "valor_liquido_nfse": valor_liquido_nfse,
            "item_lista_servico": self.fiscal_line_ids[0].service_type_id.code
            and self.fiscal_line_ids[0].service_type_id.code.replace(".", ""),
            "codigo_tributacao_nacional": self.fiscal_line_ids[
                0
            ].national_taxation_code_id.code
            or None,
            "codigo_tributacao_municipio": self.fiscal_line_ids[
                0
            ].city_taxation_code_id.code
            or None,
            "municipio_prestacao_servico": self.fiscal_line_ids[
                0
            ].issqn_fg_city_id.ibge_code
            or "",
            "discriminacao": str(self.fiscal_line_ids[0].name[:2000] or ""),
            "codigo_cnae": misc.punctuation_rm(self.fiscal_line_ids[0].cnae_id.code)
            or None,
            "valor_desconto_incondicionado": valor_desconto_incondicionado,
            "codigo_nbs": self.fiscal_line_ids[0].nbs_id.code,
            "codigo_nbs_unmasked": self.fiscal_line_ids[0].nbs_id.code_unmasked,
            "consumidor_final": self.ind_final,
            "situacao_tributaria_pis": situacao_tributaria_pis,
            "situacao_tributaria_cofins": situacao_tributaria_cofins,
            "base_calculo_pis": round(base_calculo_pis, 2),
            "base_calculo_cofins": round(base_calculo_cofins, 2),
            "base_calculo_csll": round(base_calculo_csll, 2),
            "base_calculo_ir": round(base_calculo_ir, 2),
            "base_calculo_inss": round(base_calculo_inss, 2),
            "base_calculo_icms": round(base_calculo_icms, 2),
            "aliquota_pis": round(aliquota_pis, 2),
            "aliquota_cofins": round(aliquota_cofins, 2),
            "aliquota_csll": round(aliquota_csll, 2),
            "aliquota_ir": round(aliquota_ir, 2),
            "aliquota_inss": round(aliquota_inss, 2),
            "aliquota_icms": round(aliquota_icms, 2),
            "tipo_retencao_pis_cofins": tipo_retencao_pis_cofins,
            "codigo_tributacao_iss": ISSQN_TO_TRIBUTACAO_ISS[
                self.fiscal_line_ids[0].issqn_eligibility
            ],
            "percentual_total_tributos_federais": percentual_total_tributos_federais,
            "percentual_total_tributos_estaduais": percentual_total_tributos_estaduais,
            "percentual_total_tributos_municipais": (
                percentual_total_tributos_municipais
            ),
        }

        # The IBSCBS group follows the rule of the layouts that build the DPS
        # (_nfse_export_ibscbs): without cClassTrib, CST and cIndOp the group is
        # invalid, so none of its keys is sent to the provider.
        ibscbs = self._nfse_export_ibscbs()
        line = self._nfse_ibscbs_line()
        result.update(
            {
                "codigo_indicador_operacao": (
                    line.operation_indicator_id.code if ibscbs else None
                ),
                "ibs_cbs_classificacao_tributaria": (
                    line.tax_classification_id.code if ibscbs else None
                ),
                "ibs_cbs_situacao_tributaria": (
                    line._nfse_ibscbs_cst_code() if ibscbs else None
                ),
                "ibs_cbs_base_calculo": ibs_cbs_base_calculo if ibscbs else None,
                "ibs_uf_aliquota": (ibs_uf_aliquota or None) if ibscbs else None,
                "ibs_mun_aliquota": 0.0 if ibscbs else None,
                "cbs_aliquota": (cbs_aliquota or None) if ibscbs else None,
                "ibs_uf_valor": (ibs_uf_valor or None) if ibscbs else None,
                "ibs_mun_valor": 0.0 if ibscbs else None,
                "cbs_valor": (cbs_valor or None) if ibscbs else None,
            }
        )
        result.update(self.company_id._prepare_company_service())
        foreign_trade = self._nfse_foreign_trade_data()
        if foreign_trade:
            result["comercio_exterior"] = foreign_trade

        return result

    def _prepare_dados_tomador(self):
        result = self.partner_id._prepare_service_provider(
            self.company_id.country_id.id
        )

        result.update({"complemento": self.partner_shipping_id.street2 or None})

        return result

    def _prepare_lote_rps(self):
        num_rps = self.rps_number
        currency, rate = self._nfse_foreign_currency_rate()
        customer_additional_data = self.customer_additional_data
        total_recebido = self.amount_price_gross
        carga_tributaria = self.fiscal_amount_tax
        carga_tributaria_estimada = self.amount_estimate_tax
        if currency and rate != 1.0:
            foreign_trade = self._nfse_foreign_trade_data()
            note = self.env._(
                "Valor original: %(currency)s %(value).2f, taxa de cambio: %(rate).4f",
                currency=currency.name,
                value=foreign_trade["valor_servico_moeda_original"],
                rate=rate,
            )
            customer_additional_data = (
                f"{customer_additional_data}\n{note}"
                if customer_additional_data
                else note
            )
            total_recebido = round(total_recebido * rate, 2)
            carga_tributaria = round(carga_tributaria * rate, 2)
            carga_tributaria_estimada = round(carga_tributaria_estimada * rate, 2)
        return {
            "cnpj": misc.punctuation_rm(self.company_id.partner_id.vat),
            "inscricao_municipal": misc.punctuation_rm(
                self.company_id.partner_id.l10n_br_im_code or ""
            )
            or None,
            "id": "rps" + str(num_rps),
            "numero": num_rps,
            "serie": self.document_serie_id.code or "",
            "tipo": self.rps_type,
            "data_emissao": fields.Datetime.context_timestamp(
                self, fields.Datetime.from_string(self.document_date)
            ).strftime("%Y-%m-%dT%H:%M:%S"),
            "date_in_out": fields.Datetime.context_timestamp(
                self, self.date_in_out
            ).strftime("%Y-%m-%dT%H:%M:%S"),
            "natureza_operacao": self.operation_nature,
            "regime_especial_tributacao": self.taxation_special_regime,
            "finalidade_emissao": "0",
            "consumidor_final": False,
            "indicador_destinatario": "1"
            if (self.partner_id.is_company and self.partner_id.l10n_br_ie_code)
            else "9",
            "operacao_onerosa": bool(self.fiscal_line_ids[0].operation_indicator_id),
            "optante_simples_nacional": "1"
            if self.company_id.tax_framework in TAX_FRAMEWORK_SIMPLES_ALL
            else "2",
            "incentivador_cultural": "1" if self.company_id.cultural_sponsor else "2",
            "status": "1",
            "rps_substitiuido": None,
            "intermediario_servico": None,
            "codigo_obra": self.civil_construction_code or "",
            "art": self.civil_construction_art or "",
            "carga_tributaria": carga_tributaria,
            "total_recebido": total_recebido,
            "carga_tributaria_estimada": carga_tributaria_estimada,
            "customer_additional_data": customer_additional_data,
            "fiscal_additional_data": self.fiscal_additional_data,
        }

    # -------------------------------------------------------------------------
    # RPS numbering
    #
    # A municipal NFS-e is issued out of a RPS: the number the issuer
    # assigns is the RPS number, the NFS-e number only comes back from the
    # city hall. These hooks are the NFS-e conditions that used to live in
    # l10n_br_fiscal (document name) and l10n_br_fiscal_edi (numbering and
    # event number).
    # -------------------------------------------------------------------------

    def _get_provisional_number(self):
        return self.rps_number

    def _document_number_from_serie(self):
        if self.document_type == MODELO_FISCAL_NFSE:
            if not self.rps_number:
                self.rps_number = self.document_serie_id.next_seq_number()
        else:
            return super()._document_number_from_serie()

    def _prepare_event_document_number(self):
        if not self.rps_number:
            return super()._prepare_event_document_number()
        if not self.document_number:
            return self.rps_number
        return f"{self.rps_number}-{self.document_number}"

    # -------------------------------------------------------------------------
    # IBS/CBS group (tax reform), shared by the NFS-e layouts
    # -------------------------------------------------------------------------

    def _nfse_ibscbs_line(self):
        """Return the line the IBSCBS group of the NFS-e is built from.

        A NFS-e declares a single service, so the data of the group comes from
        the first line, the same one exported for the service and its values.
        """
        self.ensure_one()
        return self.fiscal_line_ids[:1]

    def _nfse_export_ibscbs(self):
        """Return True when the NFS-e must carry the IBSCBS group.

        Like the NF-e IBSCBS group, the NFS-e one is exported as soon as the
        line carries the data of the tax reform: the cClassTrib classification
        plus the CST and the cIndOp operation indicator, both mandatory in the
        group.

        A line carrying the cClassTrib but missing one of the two other data
        would produce an invalid group. A NFS-e without the group is still a
        valid document, so the group is skipped rather than blocking the
        emission, but the reason is logged: nothing else tells the user why
        the group left the document.
        """
        self.ensure_one()
        line = self._nfse_ibscbs_line()
        if not line.tax_classification_id:
            return False
        if line._nfse_ibscbs_complete():
            return True
        missing = [
            label
            for value, label in (
                (line.operation_indicator_id, "cIndOp"),
                (line.ibs_cst_id or line.cbs_cst_id, "CST"),
            )
            if not value
        ]
        _logger.warning(
            "NFS-e %s: line %s carries the RTC classification %s but no %s, "
            "so the document is exported without the IBSCBS group.",
            self.display_name,
            line.display_name,
            line.tax_classification_id.code,
            " and no ".join(missing),
        )
        return False

    def _convert_binding_value_to_odoo(self, binding_type, object_filed, value):
        if value is None:
            return value

        value_type = ""
        for field in binding_type().member_data_items_:
            if field.name == object_filed:
                value_type = field.child_attrs.get("type", "").replace("xsd:", "")
                break

        if value_type in ("int", "byte", "nonNegativeInteger"):
            return int(value)
        elif value_type == "decimal":
            return float(value)
        elif value_type == "string":
            return str(value)
        else:
            return value
