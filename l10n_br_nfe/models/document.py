# Copyright 2019 Akretion (Raphaël Valyi <raphael.valyi@akretion.com>)
# Copyright 2019 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import base64
import logging
import re
import string
import threading
from copy import deepcopy
from datetime import datetime

from erpbrasil.base.fiscal.edoc import ChaveEdoc
from erpbrasil.transmissao import TransmissaoSOAP
from lxml import etree
from nfelib.nfe.bindings.v4_0.nfe_v4_00 import Nfe
from nfelib.nfe.bindings.v4_0.proc_nfe_v4_00 import NfeProc
from nfelib.nfe.bindings.v4_0.ret_cons_reci_nfe_v4_00 import RetConsReciNfe
from nfelib.nfe.bindings.v4_0.ret_envi_nfe_v4_00 import RetEnviNfe
from nfelib.nfe.client.v4_0.nfce import NfceClient
from nfelib.nfe.client.v4_0.nfe import NfeClient
from nfelib.nfe.ws.edoc_legacy import NFCeAdapter as edoc_nfce
from nfelib.nfe.ws.edoc_legacy import NFeAdapter as edoc_nfe
from requests import Session
from xsdata.formats.dataclass.parsers import XmlParser

from odoo import Command, _, api, fields
from odoo.exceptions import UserError, ValidationError
from odoo.tools import DEFAULT_SERVER_DATETIME_FORMAT

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    AUTORIZADO,
    CANCELADO,
    CANCELADO_DENTRO_PRAZO,
    CANCELADO_FORA_PRAZO,
    DENEGADO,
    DOCUMENT_ISSUER_COMPANY,
    DOCUMENT_STATE_CANCEL,
    DOCUMENT_STATE_DRAFT,
    DOCUMENT_STATE_OPEN,
    EDOC_PURPOSE_AJUSTE,
    EDOC_PURPOSE_CREDITO,
    EDOC_PURPOSE_DEBITO,
    EDOC_PURPOSE_DEVOLUCAO,
    EVENT_ENV_HML,
    EVENT_ENV_PROD,
    EVENTO_RECEBIDO,
    FISCAL_IN,
    FISCAL_OUT,
    LOTE_PROCESSADO,
    MODELO_FISCAL_NFCE,
    MODELO_FISCAL_NFE,
    PROCESSADOR_OCA,
    SERVICO_PARALIZADO,
    SITUACAO_FISCAL_CANCELADO,
    SITUACAO_FISCAL_CANCELADO_EXTEMPORANEO,
)
from odoo.addons.l10n_br_fiscal.tools import remove_non_ascii_characters
from odoo.addons.l10n_br_fiscal_edi.constants.fiscal import (
    DOCUMENT_STATE_AUTHORIZED,
    DOCUMENT_STATE_DENIED,
    DOCUMENT_STATE_REJECTED,
    DOCUMENT_STATE_SENDING,
)
from odoo.addons.l10n_br_fiscal_edi.tools import tax_authority_date_to_utc
from odoo.addons.spec_driven_model.models import spec_models

from ..constants.nfe import (
    FISCAL_PAYMENT_MODE,
    LOTE_EVENTO_PROCESSADO,
    NFCE_DANFE_LAYOUTS,
    NFE_CREDIT_NOTE_TAX_CLASSIFICATION,
    NFE_CREDIT_NOTE_TYPES_NO_REFERENCE,
    NFE_CREDIT_NOTE_TYPES_ONE_REFERENCE,
    NFE_CREDIT_NOTE_TYPES_WITH_TAXES,
    NFE_DANFE_LAYOUTS,
    NFE_DEBIT_NOTE_ADVANCE_PAYMENT,
    NFE_DEBIT_NOTE_ADVANCE_PAYMENT_TAX_GROUPS,
    NFE_DEBIT_NOTE_ADVANCE_PAYMENT_TAX_GROUPS_2026,
    NFE_DEBIT_NOTE_TAX_CLASSIFICATION,
    NFE_DEBIT_NOTE_TYPES_WITH_TAXES,
    NFE_ENVIRONMENTS,
    NFE_IBSCBS_GROUP_DEFAULT,
    NFE_PAYMENT_INDICATOR_CASH,
    NFE_PAYMENT_TYPE_NO_PAYMENT,
    NFE_TAX_GROUP_DOMAINS,
    NFE_TRANSMISSIONS,
    NFE_VERSIONS,
)

SITUACAO_EDOC_CANCELADA = DOCUMENT_STATE_CANCEL
SITUACAO_EDOC_EM_DIGITACAO = DOCUMENT_STATE_DRAFT
SITUACAO_EDOC_REJEITADA = DOCUMENT_STATE_REJECTED
SITUACAO_EDOC_AUTORIZADA = DOCUMENT_STATE_AUTHORIZED
SITUACAO_EDOC_DENEGADA = DOCUMENT_STATE_DENIED
SITUACAO_EDOC_A_ENVIAR = DOCUMENT_STATE_OPEN

PRODUCT_CODE_FISCAL_DOCUMENT_TYPES = ["55", "01"]
NFE_XML_NAMESPACE = {"nfe": "http://www.portalfiscal.inf.br/nfe"}

# MOC 7.0, Anexo I, rules 2B08-20 (204) and 2B08-10 (539)
NFE_DUPLICATE_KEY = "204"
NFE_DUPLICATE_DIFFERENT_KEY = "539"
NFE_DUPLICATE_CODES = (NFE_DUPLICATE_KEY, NFE_DUPLICATE_DIFFERENT_KEY)
# Access key informed in the 539 xMotivo, e.g. "[chNFe:3519...][nRec:...]".
# Letters are accepted because of the alphanumeric CNPJ.
NFE_XMOTIVO_KEY_RE = re.compile(r"chNFe\s*:?\s*([0-9A-Za-z]{44})")

_logger = logging.getLogger(__name__)


def nfelib_soap_transmission_enabled(env):
    """Is the NF-e/NFC-e SOAP transmission done by nfelib instead of erpbrasil.edoc?

    Until the nfelib SOAP clients fully replace erpbrasil.edoc, the legacy
    erpbrasil.edoc transmission remains the default. Set this system parameter
    to switch to the nfelib clients (see PR 4147).
    """
    return (
        env["ir.config_parameter"]
        .sudo()
        .get_param("l10n_br_nfe.nfelib_soap_transmission", "False")
        == "True"
    )


def webservice_is_consulta(process):
    """Is this a nfeConsultaNF response? (works for both erpbrasil.edoc and
    brazil-fiscal-client WrappedResponse objects)."""
    webservice = getattr(process, "webservice", None)
    if webservice is None:
        resposta = getattr(process, "resposta", None)
        webservice = type(resposta).__name__
    return webservice in ("nfeConsultaNF", "RetConsSitNfe")


def nfelib_issuer_cnpj_cpf(record):
    """Digits-only issuer document, as the nfelib event clients expect it.

    Without it, nfelib falls back to the CNPJ embedded in the access key and
    logs a warning, which the OCA CI log scanner turns into a build failure.
    erpbrasil.edoc does not take the argument at all.
    """
    return re.sub(r"\D", "", record.company_id.vat or "")


def filter_processador_edoc_nfe(record):
    if record.processador_edoc == PROCESSADOR_OCA and record.document_type_id.code in [
        MODELO_FISCAL_NFE,
        MODELO_FISCAL_NFCE,
    ]:
        return True
    return False


def filter_imported_nfe(record):
    """NF-e of a third party imported from its XML (no processor involved)."""
    return bool(
        record.original_xml_file_id
        and record.document_type_id.code == MODELO_FISCAL_NFE
    )


def filter_nfe_pdf(record):
    return filter_processador_edoc_nfe(record) or filter_imported_nfe(record)


class NFe(spec_models.StackedModel):
    _name = "l10n_br_fiscal.document"
    _inherit = ["l10n_br_fiscal.document", "nfe.40.infnfe"]

    _nfe40_odoo_module = "odoo.addons.l10n_br_nfe_spec.models.v4_0.leiaute_nfe_v4_00"
    _nfe40_stacking_mixin = "nfe.40.infnfe"
    # all m2o at this level will be stacked even if not required:
    _nfe40_stacking_force_paths = (
        "infnfe.total",
        "infnfe.infAdic",
        "infnfe.exporta",
        "infnfe.cobr",
        "infnfe.cobr.fat",
        "infnfe.pag",
    )
    # drop the non required stacked groups whose denormalized leaves are
    # all empty (e.g. avoid creating an inner tag for a m2o if none of the
    # denormalized inner attribute has been set). The attribute is checked
    # by spec_driven_model only when the nfe40 leiaute is the one being
    # exported, so sibling schemas stacked on this same model are not
    # affected.
    _nfe40_export_m2o_prune_empty_groups = True
    _nfe_search_keys = ["nfe40_Id"]

    # When dynamic stacking is applied the NFe structure is:
    # (+ content of the m2o is stacked in the parent / - standard m2o /
    # ≡ o2m; the mapped Odoo model may follow the tag)
    INFNFE_TREE = """
+ <infnfe>
    + <ide>
        ≡ <NFref> l10n_br_fiscal.document.related
        - <gPagAntecipado>
    - <emit> res.company
    - <avulsa>
    - <dest> res.partner
    - <retirada> res.partner
    - <entrega> res.partner
    ≡ <autXML> l10n_br_nfe.autxml
    ≡ <det> l10n_br_fiscal.document.line
    + <total>
        + <ICMSTot>
        + <ISSQNtot>
        + <retTrib>
    + <transp>
        - <transporta> res.partner
        - <retTransp>
        - <veicTransp>
        ≡ <reboque>
        ≡ <vol>
    + <cobr>
        + <fat>
        ≡ <dup>
    + <pag>
        ≡ <detPag>
    - <infIntermed>
    + <infAdic>
        ≡ <obsCont>
        ≡ <obsFisco>
        ≡ <procRef>
    + <exporta>
    - <compra>
    - <cana>
    - <infRespTec> res.partner
    - <infSolicNFF>
    - <agropecuario>
    - <infPAA>"""

    ##########################
    # NF-e spec related fields
    ##########################

    ##########################
    # NF-e tag: infNFe
    ##########################

    nfe40_versao = fields.Char(related="document_version")

    nfe_version = fields.Selection(
        selection=NFE_VERSIONS,
        string="NFe Version",
        copy=False,
        default=lambda self: self.env.company.nfe_version,
    )

    nfe40_Id = fields.Char(
        compute="_compute_id_tag",
        inverse="_inverse_nfe40_Id",
    )

    @api.model
    def _get_document_type_form_views(self):
        views = super()._get_document_type_form_views()
        for document_type in (MODELO_FISCAL_NFE, MODELO_FISCAL_NFCE):
            views[document_type] = "l10n_br_nfe.nfe_document_form_inherit"
        return views

    ##########################
    # NF-e tag: id
    # Compute Methods
    ##########################

    @api.depends("document_type_id", "document_key")
    def _compute_id_tag(self):
        """Set schema data which are not just related fields"""

        for record in self.filtered(filter_processador_edoc_nfe):
            # id
            if (
                record.document_type_id
                and record.document_type_id.prefix
                and record.document_key
            ):
                record.nfe40_Id = (
                    f"{record.document_type_id.prefix}{record.document_key}"
                )
            else:
                record.nfe40_Id = None

    ##########################
    # NF-e tag: id
    # Inverse Methods
    ##########################

    def _inverse_nfe40_Id(self):
        for record in self:
            if record.nfe40_Id:
                record.document_key = re.findall(r"\d+", str(record.nfe40_Id))[0]

    ##########################
    # NF-e tag: ide
    ##########################

    # TODO criar uma função para tratar quando for entrada, hoje é campo calculado
    nfe40_cUF = fields.Char(
        related="company_id.partner_id.state_id.ibge_code",
        string="nfe40_cUF",
    )

    # <cNF>17983659</cNF> TODO

    nfe40_natOp = fields.Char(related="operation_name")

    nfe40_mod = fields.Char(related="document_type_id.code", string="nfe40_mod")

    nfe40_serie = fields.Char(related="document_serie")

    nfe40_nNF = fields.Char(related="document_number")

    nfe40_dhEmi = fields.Datetime(related="document_date")

    nfe40_dhSaiEnt = fields.Datetime(
        compute="_compute_nfe40_dhSaiEnt",
        inverse="_inverse_nfe40_dhSaiEnt",
    )

    nfe40_tpNF = fields.Selection(
        compute="_compute_ide_data",
        inverse="_inverse_nfe40_tpNF",
    )

    nfe_dhCont = fields.Date(
        readonly=True,
        copy=False,
    )

    nfe_xJust = fields.Char(
        readonly=True,
    )

    nfe40_idDest = fields.Selection(compute="_compute_nfe40_idDest")

    nfe40_cMunFG = fields.Char(related="company_id.partner_id.city_id.ibge_code")

    nfe40_tpImp = fields.Selection(
        compute="_compute_ide_data",
        inverse="_inverse_nfe40_tpImp",
    )

    danfe_layout = fields.Selection(
        selection=NFE_DANFE_LAYOUTS + NFCE_DANFE_LAYOUTS,
    )

    nfe40_tpEmis = fields.Selection(
        related="nfe_transmission"
    )  # TODO no caso de entrada

    nfe_transmission = fields.Selection(
        selection=NFE_TRANSMISSIONS,
        string="NFe Transmission",
        copy=False,
        default=lambda self: self.env.company.nfe_transmission,
    )

    # <cDV>0</cDV> TODO

    nfe40_tpAmb = fields.Selection(related="nfe_environment")

    nfe_environment = fields.Selection(
        selection=NFE_ENVIRONMENTS,
        string="NFe Environment",
        copy=False,
        default=lambda self: self.env.company.nfe_environment,
    )

    nfe40_finNFe = fields.Selection(related="edoc_purpose")

    nfe40_tpNFDebito = fields.Selection(
        related="edoc_refund_debit_type", string="Tipo de NFe de Débito"
    )

    nfe40_tpNFCredito = fields.Selection(
        related="edoc_refund_credit_type", string="Tipo de NFe de Crédito"
    )

    nfe40_indFinal = fields.Selection(related="ind_final")

    nfe40_indPres = fields.Selection(related="ind_pres")

    nfe40_tpEnteGov = fields.Selection(
        related="public_entity_type", string="Tipo de Entidade Governamental (NFe)"
    )

    nfe40_procEmi = fields.Selection(default="0")

    nfe40_verProc = fields.Char(
        copy=False,
        default=lambda s: (
            s.env["ir.config_parameter"]
            .sudo()
            .get_param("l10n_br_nfe.version.name", default="Odoo Brasil OCA v14")
        ),
    )

    ##########################
    # NF-e tag: ide
    # Compute Methods
    ##########################

    @api.depends("fiscal_operation_type", "nfe_transmission")
    def _compute_ide_data(self):
        """Set schema data which are not just related fields"""
        for record in self:
            # tpNF
            if record.fiscal_operation_type:
                operation_2_tpNF = {
                    "out": "1",
                    "in": "0",
                }
                record.nfe40_tpNF = operation_2_tpNF[record.fiscal_operation_type]

            # tpImp
            if record.issuer == DOCUMENT_ISSUER_COMPANY:
                if record.document_type_id.code == MODELO_FISCAL_NFE:
                    record.nfe40_tpImp = record.company_id.nfe_danfe_layout

                if record.document_type_id.code == MODELO_FISCAL_NFCE:
                    record.nfe40_tpImp = record.company_id.nfce_danfe_layout

    @api.depends("partner_id", "company_id", "partner_shipping_id")
    def _compute_nfe40_idDest(self):
        for doc in self:
            company_partner = doc.company_id.partner_id
            partner = doc.partner_id
            partner_shipping = doc.partner_shipping_id
            if (
                partner_shipping
                and company_partner == partner
                and partner.state_id != partner_shipping.state_id
            ):
                doc.nfe40_idDest = "2"
            elif company_partner.state_id == partner.state_id:
                doc.nfe40_idDest = "1"
            elif company_partner.country_id == partner.country_id:
                doc.nfe40_idDest = "2"
            else:
                doc.nfe40_idDest = "3"

    @api.depends("date_in_out")
    def _compute_nfe40_dhSaiEnt(self):
        for doc in self:
            if doc.document_type == MODELO_FISCAL_NFCE:
                doc.nfe40_dhSaiEnt = None
            else:
                doc.nfe40_dhSaiEnt = doc.date_in_out

    ##########################
    # NF-e tag: ide
    # Inverse Methods
    ##########################

    def _inverse_nfe40_tpNF(self):
        for doc in self:
            if doc.nfe40_tpNF:
                tpNF_2_operation = {
                    "1": "out",
                    "0": "in",
                }
                doc.fiscal_operation_type = tpNF_2_operation[doc.nfe40_tpNF]

    def _inverse_nfe40_tpImp(self):
        for doc in self:
            if doc.nfe40_tpImp:
                doc.danfe_layout = doc.nfe40_tpImp

    def _inverse_nfe40_tpEmis(self):
        for doc in self:
            if doc.nfe40_tpEmis:
                doc.nfe_transmission = doc.nfe40_tpEmis

    def _inverse_nfe40_dhSaiEnt(self):
        for doc in self:
            if doc.document_type == MODELO_FISCAL_NFCE:
                doc.nfe40_dhSaiEnt = None
            else:
                doc.date_in_out = doc.nfe40_dhSaiEnt

    ##########################
    # NF-e tag: NFref
    ##########################

    nfe40_NFref = fields.One2many(
        comodel_name="l10n_br_fiscal.document.related",
        related="document_related_ids",
        inverse_name="document_id",
    )

    ##########################
    # NF-e tag: emit
    ##########################

    # emit and dest are not related fields as their related fields
    # can change depending if it's and incoming our outgoing NFe
    # specially when importing (ERP NFe migration vs supplier Nfe).
    nfe40_emit = fields.Many2one(
        comodel_name="res.company",
        compute="_compute_nfe_emit_data",
        string="Emit",
    )

    nfe40_CRT = fields.Selection(
        related="company_id.tax_framework",
        string="Código de Regime Tributário (NFe)",
    )

    ##########################
    # NF-e tag: emit
    # Compute Methods
    ##########################

    def _compute_nfe_emit_data(self):
        for doc in self:  # TODO if out
            doc.nfe40_emit = doc.company_id

    def _set_nfe40_IEST(self):
        self.ensure_one()
        iest = ""
        if self.partner_id:
            dest_state_id = self.partner_id.state_id
            if dest_state_id in self.company_id.state_tax_number_ids.mapped("state_id"):
                stn_id = self.company_id.state_tax_number_ids.filtered(
                    lambda stn: stn.state_id == dest_state_id
                )
                iest = stn_id.l10n_br_ie_code
                iest = re.sub("[^0-9]+", "", iest)
        self.company_l10n_br_ie_code_st = iest

    ##########################
    # NF-e tag: dest
    ##########################

    nfe40_dest = fields.Many2one(
        comodel_name="res.partner",
        compute="_compute_nfe_dest_data",
        readonly=True,
        string="Dest",
    )

    nfe40_indIEDest = fields.Selection(
        related="partner_id.ind_ie_dest",
        string="Contribuinte do ICMS (NFe)",
    )

    ##########################
    # NF-e tag: dest
    # Compute Methods
    ##########################

    @api.depends("partner_id")
    def _compute_nfe_dest_data(self):
        for doc in self:  # TODO if out
            if (
                doc.partner_id.is_anonymous_consumer
                and not doc.partner_id.vat
                and doc.document_type == MODELO_FISCAL_NFCE
            ):
                doc.nfe40_dest = None
            else:
                doc.nfe40_dest = doc.partner_id

    ##########################
    # NF-e tag: entrega
    ##########################

    nfe40_entrega = fields.Many2one(
        comodel_name="res.partner",
        compute="_compute_nfe_entrega_data",
        string="Entrega",
    )

    ##########################
    # NF-e tag: entrega
    # Compute Methods
    ##########################

    @api.depends("partner_shipping_id")
    def _compute_nfe_entrega_data(self):
        for rec in self:
            if (
                rec.document_type == MODELO_FISCAL_NFCE
                and rec.partner_shipping_id.is_anonymous_consumer
            ):
                rec.nfe40_entrega = None
            elif rec.partner_id == rec.partner_shipping_id:
                # local de entrega: informar apenas se diferente do destinatário
                rec.nfe40_entrega = None
            else:
                rec.nfe40_entrega = rec.partner_shipping_id

    ##########################
    # NF-e tag: retirada
    ##########################

    nfe40_retirada = fields.Many2one(comodel_name="res.partner")

    ##########################
    # NF-e tag: det
    ##########################

    nfe40_det = fields.One2many(
        comodel_name="l10n_br_fiscal.document.line",
        inverse_name="document_id",
        related="fiscal_line_ids",
    )

    ##########################
    # NF-e tag: ICMSTot
    ##########################

    nfe40_vBC = fields.Monetary(string="BC do ICMS", related="amount_icms_base")

    nfe40_vICMS = fields.Monetary(related="amount_icms_value")

    # Must match the sum of the items that carry the ICMS relief (vICMSDeson)
    nfe40_vICMSDeson = fields.Monetary(compute="_compute_nfe40_vICMSDeson")

    @api.depends("fiscal_line_ids.icms_relief_id", "fiscal_line_ids.icms_relief_value")
    def _compute_nfe40_vICMSDeson(self):
        for doc in self:
            doc.nfe40_vICMSDeson = sum(
                line.icms_relief_value
                for line in doc.fiscal_line_ids
                if line.icms_relief_id
            )

    # Must match the sum of the items that carry ICMSUFDest
    nfe40_vFCPUFDest = fields.Monetary(compute="_compute_nfe40_ICMSUFDest_totals")

    nfe40_vICMSUFDest = fields.Monetary(compute="_compute_nfe40_ICMSUFDest_totals")

    nfe40_vICMSUFRemet = fields.Monetary(compute="_compute_nfe40_ICMSUFDest_totals")

    @api.depends(
        "fiscal_line_ids.partner_id.ind_ie_dest",
        "fiscal_line_ids.partner_id.state_id",
        "fiscal_line_ids.partner_id.country_id",
        "fiscal_line_ids.company_id.state_id",
        "fiscal_line_ids.company_id.country_id",
        "fiscal_line_ids.icms_value",
        "fiscal_line_ids.icmsfcp_value",
        "fiscal_line_ids.icms_destination_value",
        "fiscal_line_ids.icms_origin_value",
    )
    def _compute_nfe40_ICMSUFDest_totals(self):
        for record in self:
            lines = record.fiscal_line_ids.filtered(
                lambda line: line._nfe40_has_ICMSUFDest()
            )
            record.nfe40_vFCPUFDest = sum(lines.mapped("icmsfcp_value"))
            record.nfe40_vICMSUFDest = sum(lines.mapped("icms_destination_value"))
            record.nfe40_vICMSUFRemet = sum(lines.mapped("icms_origin_value"))

    nfe40_vFCP = fields.Monetary(compute="_compute_nfe40_vFCP")

    @api.depends(
        "fiscal_line_ids.icmsfcp_percent",
        "fiscal_line_ids.icmsfcp_value",
        "fiscal_line_ids.ind_final",
        "fiscal_line_ids.cfop_destination",
    )
    def _compute_nfe40_vFCP(self):
        for record in self:
            lines = record.fiscal_line_ids.filtered(lambda line: line._nfe40_has_vFCP())
            record.nfe40_vFCP = sum(lines.mapped("icmsfcp_value"))

    nfe40_vBCST = fields.Monetary(related="amount_icmsst_base")

    nfe40_vST = fields.Monetary(related="amount_icmsst_value")

    nfe40_vFCPST = fields.Monetary(related="amount_icmsfcpst_value")

    # <vFCPSTRet>0.00</vFCPSTRet> TODO

    nfe40_vProd = fields.Monetary(related="amount_price_gross")

    nfe40_vFrete = fields.Monetary(related="amount_freight_value")

    nfe40_vSeg = fields.Monetary(related="amount_insurance_value")

    # TODO  Verificar as operações de bonificação se o desconto sai correto
    # nfe40_vDesc = fields.Monetary(related="amount_financial_discount_value")
    # nfe40_vDesc = fields.Monetary(related="amount_discount_value")
    nfe40_vDesc = fields.Monetary(
        string="Montante de Desconto",
        related="amount_discount_value",
    )

    nfe40_vII = fields.Monetary(related="amount_ii_value")

    nfe40_vIPI = fields.Monetary(related="amount_ipi_value")

    # <vIPIDevol>0.00</vIPIDevol> TODO

    nfe40_vPIS = fields.Monetary(
        string="Valor do PIS (NFe)", related="amount_pis_value"
    )

    nfe40_vCOFINS = fields.Monetary(
        string="valor do COFINS (NFe)", related="amount_cofins_value"
    )

    nfe40_vOutro = fields.Monetary(
        string="Outros Custos",
        related="amount_other_value",
    )

    # vNF has no IBS nor CBS (NT 2025.002, rule W16-10); the total with the
    # ones charged on top of the price goes in vNFTot (NT 2026.008).
    # The withholdings go in the retTrib group and do not reduce vNF (MOC,
    # grupo W, vNF), so they are added back to the net fiscal total.
    nfe40_vNF = fields.Monetary(compute="_compute_nfe40_vNF")

    @api.depends("fiscal_total_without_rtc", "amount_tax_withholding")
    def _compute_nfe40_vNF(self):
        for doc in self:
            doc.nfe40_vNF = doc.fiscal_total_without_rtc + doc.amount_tax_withholding

    nfe40_vTotTrib = fields.Monetary(related="amount_estimate_tax")

    ##########################
    # NF-e tag: IBSCBSTot
    ##########################

    # IBSCBSTot fields - computed from document lines
    nfe40_vBCIBSCBS = fields.Monetary(
        string="Total Base de Calculo IBS/CBS",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    # gIBS fields
    nfe40_vIBS = fields.Monetary(
        string="Valor total do IBS",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vCredPres = fields.Monetary(
        string="Total do Crédito Presumido",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vCredPresCondSus = fields.Monetary(
        string="Total do Crédito Presumido Condição Suspensiva",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    # gIBSUF fields
    nfe40_vDifIBSUF = fields.Monetary(
        string="Total do Diferimento IBS UF",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vDevTribIBSUF = fields.Monetary(
        string="Total de devoluções de tributos IBS UF",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vIBSUF = fields.Monetary(
        string="Valor total do IBS Estadual",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    # gIBSMun fields
    nfe40_vDifIBSMun = fields.Monetary(
        string="Total do Diferimento IBS Municipal",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vDevTribIBSMun = fields.Monetary(
        string="Total de devoluções de tributos IBS Municipal",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vIBSMun = fields.Monetary(
        string="Valor total do IBS Municipal",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    # gCBS fields
    nfe40_vDifCBS = fields.Monetary(
        string="Total do Diferimento CBS",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vDevTribCBS = fields.Monetary(
        string="Total de devoluções de tributos CBS",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vCBS = fields.Monetary(
        string="Valor total da CBS",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vCredPresCBS = fields.Monetary(
        string="Total do Crédito Presumido CBS",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    nfe40_vCredPresCondSusCBS = fields.Monetary(
        string="Total do Crédito Presumido Condição Suspensiva CBS",
        compute="_compute_nfe40_IBSCBSTot_fields",
    )

    @api.depends(
        "fiscal_line_ids.ibs_base",
        "fiscal_line_ids.cbs_base",
        "fiscal_line_ids.ibs_value",
        "fiscal_line_ids.cbs_value",
        "fiscal_line_ids.ibs_cst_id",
        "fiscal_line_ids.tax_classification_id",
    )
    def _compute_nfe40_IBSCBSTot_fields(self):
        """Compute IBSCBSTot fields from document lines"""
        for record in self:
            if not record.fiscal_line_ids:
                record.nfe40_vBCIBSCBS = 0.0
                record.nfe40_vIBS = 0.0
                record.nfe40_vIBSUF = 0.0
                record.nfe40_vIBSMun = 0.0
                record.nfe40_vCBS = 0.0
                record.nfe40_vCredPres = 0.0
                record.nfe40_vCredPresCondSus = 0.0
                record.nfe40_vDifIBSUF = 0.0
                record.nfe40_vDevTribIBSUF = 0.0
                record.nfe40_vDifIBSMun = 0.0
                record.nfe40_vDevTribIBSMun = 0.0
                record.nfe40_vDifCBS = 0.0
                record.nfe40_vDevTribCBS = 0.0
                record.nfe40_vCredPresCBS = 0.0
                record.nfe40_vCredPresCondSusCBS = 0.0
                continue

            # Calculate totals from the lines that inform gIBSCBS: credit
            # transfers and adjustments have their own groups
            lines = record.fiscal_line_ids.filtered(
                lambda line: line._nfe_ibscbs_group() == NFE_IBSCBS_GROUP_DEFAULT
            )
            total_ibs_base = sum(lines.mapped("ibs_base")) or sum(
                lines.mapped("cbs_base")
            )

            total_ibs_value = sum(lines.mapped("ibs_value"))
            total_cbs_value = sum(lines.mapped("cbs_value"))

            # Calculate IBS UF and Municipal (simplified)
            # In a complete implementation, these should be calculated separately
            total_ibs_uf = total_ibs_value  # Simplified
            total_ibs_mun = 0.0  # Simplified

            record.nfe40_vBCIBSCBS = total_ibs_base
            record.nfe40_vIBS = total_ibs_value
            record.nfe40_vIBSUF = total_ibs_uf
            record.nfe40_vIBSMun = total_ibs_mun
            record.nfe40_vCBS = total_cbs_value
            record.nfe40_vCredPres = 0.0
            record.nfe40_vCredPresCondSus = 0.0
            record.nfe40_vDifIBSUF = 0.0
            record.nfe40_vDevTribIBSUF = 0.0
            record.nfe40_vDifIBSMun = 0.0
            record.nfe40_vDevTribIBSMun = 0.0
            record.nfe40_vDifCBS = 0.0
            record.nfe40_vDevTribCBS = 0.0
            record.nfe40_vCredPresCBS = 0.0
            record.nfe40_vCredPresCondSusCBS = 0.0

    def _export_tag_nfe_40_ibscbstot(self, xsd_fields, class_obj, export_dict):
        """Export the IBSCBSTot group of the document (NT 2025.002).

        Dispatched by the spec_driven_model per tag hooks while exporting
        the nfe40_IBSCBSTot field of the nfe.40.total class: the comodel is
        the reusable nfe.40.tibscbsmonotot type, so the class name dispatch
        would not match the IBSCBSTot tag name. This method and the
        _export_tag_nfe_40_g* ones below only populate export_dict; the
        framework assembles the bindings.
        """
        # Export IBSCBSTot only when the lines export the IBSCBS group
        if not self._nfe_export_ibscbs_totals():
            return

        export_dict["vBCIBSCBS"] = self.nfe40_vBCIBSCBS

    def _export_tag_nfe_40_gibs(self, xsd_fields, class_obj, export_dict):
        export_dict["vIBS"] = self.nfe40_vIBS
        export_dict["vCredPres"] = self.nfe40_vCredPres
        export_dict["vCredPresCondSus"] = self.nfe40_vCredPresCondSus

    def _export_tag_nfe_40_gibsuf(self, xsd_fields, class_obj, export_dict):
        export_dict["vDif"] = self.nfe40_vDifIBSUF
        export_dict["vDevTrib"] = self.nfe40_vDevTribIBSUF
        export_dict["vIBSUF"] = self.nfe40_vIBSUF

    def _export_tag_nfe_40_gibsmun(self, xsd_fields, class_obj, export_dict):
        export_dict["vDif"] = self.nfe40_vDifIBSMun
        export_dict["vDevTrib"] = self.nfe40_vDevTribIBSMun
        export_dict["vIBSMun"] = self.nfe40_vIBSMun

    def _export_tag_nfe_40_gcbs(self, xsd_fields, class_obj, export_dict):
        export_dict["vDif"] = self.nfe40_vDifCBS
        export_dict["vDevTrib"] = self.nfe40_vDevTribCBS
        export_dict["vCBS"] = self.nfe40_vCBS
        export_dict["vCredPres"] = self.nfe40_vCredPresCBS
        export_dict["vCredPresCondSus"] = self.nfe40_vCredPresCondSusCBS

    def _export_tag_nfe_40_gestornocred(self, xsd_fields, class_obj, export_dict):
        """Total of the credit reversal of the items (rules W59f-10 and
        W59g-10)."""
        lines = self.fiscal_line_ids.filtered(
            lambda line: line._nfe_ibscbs_credit_reversal()
        )
        if lines:
            export_dict["vIBSEstCred"] = sum(lines.mapped("ibs_value"))
            export_dict["vCBSEstCred"] = sum(lines.mapped("cbs_value"))

    ##########################
    # NF-e tag: ISSQNtot
    ##########################

    # TODO

    ##########################
    # NF-e tag: retTrib
    ##########################

    nfe40_vRetPIS = fields.Monetary(related="amount_pis_wh_value")

    nfe40_vRetCOFINS = fields.Monetary(related="amount_cofins_wh_value")

    nfe40_vRetCSLL = fields.Monetary(related="amount_csll_wh_value")

    nfe40_vBCIRRF = fields.Monetary(related="amount_irpj_wh_base")

    nfe40_vIRRF = fields.Monetary(related="amount_irpj_wh_value")

    ##########################
    # NF-e tag: transp
    ##########################

    nfe40_modFrete = fields.Selection(default="9")

    ##########################
    # NF-e tag: transporta
    ##########################

    nfe40_transporta = fields.Many2one(comodel_name="res.partner")

    ##########################
    # NF-e tag: infAdic
    ##########################

    nfe40_infAdFisco = fields.Char(compute="_compute_nfe40_additional_data")

    ##########################
    # NF-e tag: infCpl
    ##########################

    nfe40_infCpl = fields.Char(
        compute="_compute_nfe40_additional_data",
    )

    nfe40_infNFeSupl = fields.Many2one(
        comodel_name="l10n_br_fiscal.document.supplement",
    )

    @api.depends("fiscal_additional_data", "fiscal_additional_data")
    def _compute_nfe40_additional_data(self):
        for record in self:
            record.nfe40_infCpl = False
            record.nfe40_infAdFisco = False
            if record.fiscal_additional_data:
                record.nfe40_infAdFisco = remove_non_ascii_characters(
                    record.fiscal_additional_data
                )
            if record.customer_additional_data:
                record.nfe40_infCpl = remove_non_ascii_characters(
                    record.customer_additional_data
                )

    ##########################
    # NF-e tag: fat
    ##########################

    nfe40_nFat = fields.Char(related="document_number")

    nfe40_vOrig = fields.Monetary(related="amount_financial_total_gross")

    nfe40_vLiq = fields.Monetary(related="amount_financial_total")

    ##########################
    # NF-e tag: infRespTec
    ##########################

    nfe40_infRespTec = fields.Many2one(
        comodel_name="res.partner",
        related="company_id.technical_support_id",
    )

    ##########################
    # NF-e tag: autXML
    ##########################

    # The comodel is declared here instead of being left to the spec remapping
    # done at setup time: account.move copies this field through _inherits and,
    # when it is set up first (it depends on the module loading order), the
    # copy keeps pointing to the abstract nfe.40.autxml, which has no partner.
    nfe40_autXML = fields.One2many(comodel_name="l10n_br_nfe.autxml")

    def _get_nfe40_autxml_partners(self):
        """Partners the company of the document authorizes to download the XML."""
        self.ensure_one()
        company = self.company_id
        partners = self.env["res.partner"]
        if company.accountant_id and company.nfe_authorize_accountant_download_xml:
            partners |= company.accountant_id
        if (
            company.technical_support_id
            and company.nfe_authorize_technical_download_xml
        ):
            partners |= company.technical_support_id
        return partners

    @api.model_create_multi
    def create(self, vals_list):
        documents = super().create(vals_list)
        # Done after create, not as a field default: a default can only read
        # the company the user is working on, and the company of the document
        # is only settled here (through account.move it comes as
        # proxy_company_id). Documents created with their own autXML keep it.
        self.env["l10n_br_nfe.autxml"].create(
            [
                {"nfe40_autXML_infNFe_id": document.id, "partner_id": partner.id}
                for document in documents
                if not document.nfe40_autXML
                for partner in document._get_nfe40_autxml_partners()
            ]
        )
        return documents

    ################################
    # Framework Spec model's methods
    ################################

    def _nfe_export_ibscbs_totals(self):
        """Return True when the document lines export the IBSCBS group"""
        self.ensure_one()
        return bool(self.fiscal_line_ids.filtered("tax_classification_id"))

    def _export_value_nfe40_tpAmb(self, class_obj, member_spec, export_value=None):
        # make the environment visible to the other export hooks: in
        # homologation the name of the destinatario is anonymized
        self.env.context = dict(self.env.context)
        self.env.context.update({"tpAmb": self.nfe40_tpAmb})
        return None

    def _export_value_nfe40_vNFTot(self, class_obj, member_spec, export_value=None):
        # NT 2025.002 (rule W60): total of the NF-e considering the
        # IBS/CBS/IS taxes. This mirrors fiscal_amount_total, which
        # already honors each tax group's "tax_include" flag: taxes
        # flagged as included in the price do not add to the total,
        # taxes flagged as "outside" do. In the 2026 transition the
        # IBS/CBS/IS groups are set as included, so vNFTot equals vNF;
        # switching those groups to "outside" makes them compose the
        # total automatically, with no code change.
        if not self._nfe_export_ibscbs_totals():
            return False
        # Withholdings do not reduce the total either (retTrib).
        amount = self.fiscal_amount_total + self.amount_tax_withholding
        return f"{amount:.2f}"

    def _export_m2o_nfe40_ISSQNtot(self, xsd_required, class_obj):
        if not any(
            t == "issqn" for t in self.nfe40_det.mapped("product_id.tax_icms_or_issqn")
        ):
            return False
        # the hook exempts the group from the generic pruning of the empty
        # optional stacked groups: keep leaving the optional totals out
        # while none of their denormalized leaves is set
        if not xsd_required and self._export_m2o_stacking_point_empty("nfe40_ISSQNtot"):
            return False
        return None

    def _export_m2o_nfe40_enderDest(self, xsd_required, class_obj):
        # enderDest is always declared, even when empty: the hook exempts
        # the field from the pruning of empty optional stacked groups
        return None

    def _export_m2o_nfe40_emit(self, xsd_required, class_obj):
        if self.fiscal_operation_type == "out" and self.issuer == "company":
            self._set_nfe40_IEST()
            res = self._export_m2o_generic("nfe40_emit", xsd_required, class_obj)
            if self.company_l10n_br_ie_code_st:
                res.IEST = self.company_l10n_br_ie_code_st
            return res
        return None

    def _export_m2o_nfe40_dest(self, xsd_required, class_obj):
        if not self.nfe40_dest:
            # <dest> is optional in the leiaute: leave it out rather than
            # exporting an empty group. The hook is dispatched even when the
            # m2o is empty, so it has to make this decision itself.
            return False
        if self.document_type == MODELO_FISCAL_NFCE:
            if not self.partner_id.vat:
                return False
            # CPF or CNPJ come from the partner, without punctuation
            res = self._export_m2o_generic("nfe40_dest", xsd_required, class_obj)
            res.enderDest = None
            res.xNome = None
            return res
        return None

    def _export_o2m_nfe40_det(self, relational_data, class_obj):
        i = 0
        for field_data in relational_data:
            i += 1
            field_data.nItem = i
        return relational_data

    def _export_o2m_nfe40_NFref(self, relational_data, class_obj):
        if self.edoc_purpose == EDOC_PURPOSE_DEVOLUCAO:
            # Return NF-e reference the original documents per item in
            # det/DFeReferenciado and NFref is forbidden (NT 2025.002,
            # VC02-14 and VC02-05). The related documents are kept.
            return []
        return relational_data

    @api.model
    def _prepare_import_dict(
        self, values, model=None, parent_dict=None, defaults_model=None
    ):
        res = super()._prepare_import_dict(values, model, parent_dict, defaults_model)
        res["imported_document"] = True
        if "nfe40_mod" in values:
            res["document_type_id"] = (
                self.env["l10n_br_fiscal.document.type"]
                .search([("code", "=", values["nfe40_mod"])], limit=1)
                .id
            )
        return res

    @api.model
    def _build_attr(self, node, fields, vals, path, attr):
        key = f"nfe40_{attr[1].metadata.get('name', attr[0])}"
        if key in ("nfe40_IBSCBSTot", "nfe40_ISTot"):
            # IBSCBSTot/ISTot totals are computed from lines, skip importing
            return
        return super()._build_attr(node, fields, vals, path, attr)

    def _build_many2one(self, comodel, vals, new_value, key, value, path):
        if key == "nfe40_entrega" and self.env.context.get("edoc_type") == "in":
            enderEntreg_value = self.env["res.partner"].build_attrs(value, path=path)
            new_value.update(enderEntreg_value)
            # An <entrega> without CNPJ has no owner to look for: searching
            # vat = False would match the first partner without a vat.
            delivery_cnpj = new_value.get("nfe40_CNPJ")
            parent_partner_match = self.env["res.partner"]
            if delivery_cnpj:
                parent_partner_match = parent_partner_match.search(
                    [("vat", "=", delivery_cnpj)], limit=1
                )
            new_vals = {
                "nfe40_CNPJ": False,
                "type": "delivery",
                "parent_id": parent_partner_match.id,
                "company_type": "person",
            }
            new_value.update(new_vals)
            # Store the delivery address on the stored partner_shipping_id
            # field (like emit/dest write to partner_id). nfe40_entrega is a
            # non-stored computed field, so writing to it would silently drop
            # the imported delivery address.
            super()._build_many2one(
                self.env["res.partner"],
                vals,
                new_value,
                "partner_shipping_id",
                value,
                path,
            )
        elif key == "nfe40_emit" and self.env.context.get("edoc_type") == "in":
            enderEmit_value = self.env["res.partner"].build_attrs(
                value.enderEmit, path=path
            )
            new_value.update(enderEmit_value)
            company_vat = self.env.company.vat.translate(
                str.maketrans("", "", string.punctuation)
            )
            emit_vat = False
            if new_value.get("nfe40_CNPJ"):
                emit_vat = new_value.get("nfe40_CNPJ").translate(
                    str.maketrans("", "", string.punctuation)
                )
                new_value["is_company"] = True
            elif new_value.get("nfe40_CPF"):
                emit_vat = new_value.get("nfe40_CPF").translate(
                    str.maketrans("", "", string.punctuation)
                )
                new_value["is_company"] = False
            if company_vat != emit_vat:
                vals["issuer"] = "partner"
            new_value["vat"] = emit_vat
            # Capture the emitente's tax regime (CRT) into the supplier
            # partner's tax_framework (Simples Nacional vs Regime Normal),
            # which drives the tax mapping and SPED reporting.
            crt = getattr(value, "CRT", None)
            if crt is not None:
                new_value["tax_framework"] = str(getattr(crt, "value", crt))
            super()._build_many2one(
                self.env["res.partner"], vals, new_value, "partner_id", value, path
            )
        elif key == "nfe40_dest" and self.env.context.get("edoc_type") == "out":
            enderDest_value = self.env["res.partner"].build_attrs(
                value.enderDest, path=path
            )
            new_value.update(enderDest_value)
            company_vat = self.env.company.vat.translate(
                str.maketrans("", "", string.punctuation)
            )
            # A recipient abroad has neither CNPJ nor CPF: it is identified by
            # idEstrangeiro, so there is no document number to compare with the
            # company or to store as the partner vat.
            dest_vat = (
                new_value.get("nfe40_CNPJ") or new_value.get("nfe40_CPF") or ""
            ).translate(str.maketrans("", "", string.punctuation))
            if company_vat != dest_vat:
                vals["issuer"] = "partner"
            new_value["is_company"] = True
            if dest_vat:
                new_value["vat"] = dest_vat
            super()._build_many2one(
                self.env["res.partner"], vals, new_value, "partner_id", value, path
            )
        elif (
            self.env.context.get("edoc_type") == "in"
            and key
            in [
                "nfe40_dest",
                "nfe40_enderDest",
            ]
        ) or (
            self.env.context.get("edoc_type") == "out"
            and key
            in [
                "nfe40_emit",
                "nfe40_enderEmit",
            ]
        ):
            # this would be the emit/company data, but we won't update it on
            # NFe import so just do nothing
            return
        elif (
            self._name == "account.invoice"
            and comodel._name == "l10n_br_fiscal.document"
        ):
            # module l10n_br_account_nfe
            # stacked m2o
            vals.update(new_value)
        else:
            super()._build_many2one(comodel, vals, new_value, key, value, path)

    ################################
    # Business Model Methods
    ################################

    @api.constrains("document_type", "state_edoc", "fiscal_line_ids")
    def _check_product_default_code(self):
        for rec in self.filtered(filter_processador_edoc_nfe):
            if (
                rec.document_type in PRODUCT_CODE_FISCAL_DOCUMENT_TYPES
                and rec.state_edoc == DOCUMENT_STATE_OPEN
            ):
                for line in rec.fiscal_line_ids:
                    if not line.product_id.default_code and not line.nfe40_cProd:
                        raise ValidationError(
                            _(
                                f"The product {line.product_id.display_name} "
                                f"must have a default code or the product code "
                                f"line field (nfe40_cProd) should be filled."
                            )
                        )

    @api.constrains("document_date", "document_key", "state_edoc")
    def _check_document_date_key(self):
        for rec in self.filtered(filter_processador_edoc_nfe):
            if rec.document_key and rec.document_date:
                key_date_str = rec.document_key[2:6]
                key_date = datetime.strptime(key_date_str, "%y%m")

                # Converting the document_date to the user's timezone
                # This is necessary because the NFe is printed
                # using the user's local timezone
                document_date = fields.Datetime.context_timestamp(
                    rec, rec.document_date
                )

                if rec.state_edoc in [
                    DOCUMENT_STATE_OPEN,
                    DOCUMENT_STATE_AUTHORIZED,
                ] and (
                    key_date.year != document_date.year
                    or key_date.month != document_date.month
                ):
                    raise ValidationError(
                        _(
                            "The document date does not match the date in the document "
                            "key."
                        )
                    )

    def _document_number(self):
        # TODO: Criar campos no fiscal para codigo aleatorio e digito verificador,
        # pois outros modelos também precisam dessescampos: CT-e, MDF-e etc
        result = super()._document_number()
        for record in self.filtered(filter_processador_edoc_nfe):
            if record.document_key:
                try:
                    chave = ChaveEdoc(record.document_key)
                    record.nfe40_cNF = chave.codigo_aleatorio
                    record.nfe40_cDV = chave.digito_verificador
                except Exception as e:
                    raise ValidationError(
                        _(
                            "%(name)s:\n %(error)s",
                            name=record.document_type_id.name,
                            error=e,
                        )
                    ) from e
        return result

    def _document_check(self):
        result = super()._document_check()
        for record in self.filtered(filter_processador_edoc_nfe):
            record._check_nfe_credit_debit_note()
            record._check_nfe_item_references()
        return result

    def _nfe_note_forbidden_tax_groups(self):
        """Tax groups of the items that the credit or debit note cannot
        inform: it only informs IBS and CBS (NT 2025.002, rule B25-80)."""
        self.ensure_one()
        if self.edoc_purpose not in (EDOC_PURPOSE_CREDITO, EDOC_PURPOSE_DEBITO) or (
            self.edoc_refund_credit_type in NFE_CREDIT_NOTE_TYPES_WITH_TAXES
            or self.edoc_refund_debit_type in NFE_DEBIT_NOTE_TYPES_WITH_TAXES
        ):
            return set()
        groups = set(NFE_TAX_GROUP_DOMAINS)
        if self.edoc_refund_debit_type == NFE_DEBIT_NOTE_ADVANCE_PAYMENT:
            groups -= set(NFE_DEBIT_NOTE_ADVANCE_PAYMENT_TAX_GROUPS)
            if (self.document_date or fields.Datetime.now()).year == 2026:
                groups -= set(NFE_DEBIT_NOTE_ADVANCE_PAYMENT_TAX_GROUPS_2026)
        return groups

    def _check_nfe_credit_debit_note(self):
        """Check the credit and debit notes as the SEFAZ does (NT 2025.002)."""
        self.ensure_one()
        if self.issuer != DOCUMENT_ISSUER_COMPANY:
            return
        credit = self.edoc_purpose == EDOC_PURPOSE_CREDITO
        debit = self.edoc_purpose == EDOC_PURPOSE_DEBITO
        credit_type = self.edoc_refund_credit_type
        debit_type = self.edoc_refund_debit_type
        errors = []
        if (credit or debit) and self.document_type_id.code != MODELO_FISCAL_NFE:
            errors.append(_("Only a NF-e (model 55) can be a credit or debit note."))
        # B25-110 and B25-120
        if credit and self.fiscal_operation_type != FISCAL_IN:
            errors.append(_("A credit note must be an incoming NF-e."))
        if debit and self.fiscal_operation_type != FISCAL_OUT:
            errors.append(_("A debit note must be an outgoing NF-e."))
        # B25.1-10, B25.1-20, B25.2-10 and B25.2-20
        if credit and not credit_type:
            errors.append(_("Set the credit note type."))
        if debit and not debit_type:
            errors.append(_("Set the debit note type."))
        if credit_type and not credit:
            errors.append(_("Only a credit note can have a credit note type."))
        if debit_type and not debit:
            errors.append(_("Only a debit note can have a debit note type."))
        if credit and credit_type:
            errors += self._check_nfe_credit_note_references()
        if self.document_type_id.code == MODELO_FISCAL_NFE:
            errors += self._check_nfe_note_lines()
        if errors:
            raise UserError(
                _(
                    "NF-e credit or debit note:\n%(errors)s",
                    errors="\n".join(errors),
                )
            )

    def _check_nfe_credit_note_references(self):
        self.ensure_one()
        errors = []
        credit_type = self.edoc_refund_credit_type
        related = self.document_related_ids
        # B25.2-30
        if credit_type == "02" and (
            (self.document_date or fields.Datetime.now()).year < 2029
        ):
            errors.append(_("The credit note type 02 can only be used from 2029."))
        # B25-30, B25-40 and B25-65
        if credit_type in NFE_CREDIT_NOTE_TYPES_ONE_REFERENCE and len(related) != 1:
            errors.append(
                _(
                    "A credit note of type %(type)s must reference exactly one NF-e.",
                    type=credit_type,
                )
            )
        if credit_type in NFE_CREDIT_NOTE_TYPES_NO_REFERENCE and related:
            errors.append(
                _(
                    "A credit note of type %(type)s cannot reference documents.",
                    type=credit_type,
                )
            )
        # B25-100: a return (type 03) can also reference a NFC-e
        models = [MODELO_FISCAL_NFE]
        if credit_type == "03":
            models.append(MODELO_FISCAL_NFCE)
        if related.filtered(lambda r: r.document_type_code not in models):
            errors.append(
                _(
                    "A credit note can only reference NF-e (model 55), or a "
                    "NFC-e (model 65) when it is a return (type 03)."
                )
            )
        return errors

    def _check_nfe_note_lines(self):
        """cClassTrib of the note type (rules UB14-60, UB14-70 and UB14-80)
        and taxes other than IBS and CBS (rule B25-80) on the items."""
        self.ensure_one()
        errors = []
        note = False
        required_code = False
        if self.edoc_purpose == EDOC_PURPOSE_CREDITO:
            note = (EDOC_PURPOSE_CREDITO, self.edoc_refund_credit_type)
            required_code = NFE_CREDIT_NOTE_TAX_CLASSIFICATION.get(note[1])
        elif self.edoc_purpose == EDOC_PURPOSE_DEBITO:
            note = (EDOC_PURPOSE_DEBITO, self.edoc_refund_debit_type)
            required_code = NFE_DEBIT_NOTE_TAX_CLASSIFICATION.get(note[1])
        purpose_names = dict(
            self._fields["edoc_purpose"]._description_selection(self.env)
        )
        note_codes = {}
        for purpose, code_by_type in (
            (EDOC_PURPOSE_CREDITO, NFE_CREDIT_NOTE_TAX_CLASSIFICATION),
            (EDOC_PURPOSE_DEBITO, NFE_DEBIT_NOTE_TAX_CLASSIFICATION),
        ):
            for note_type, code in code_by_type.items():
                note_codes.setdefault(code, []).append((purpose, note_type))
        forbidden_domains = {
            domain
            for group in self._nfe_note_forbidden_tax_groups()
            for domain in NFE_TAX_GROUP_DOMAINS[group]
        }
        for line in self.fiscal_line_ids:
            label = line.name or line.product_id.display_name
            code = line.tax_classification_id.code
            if required_code and code != required_code:
                errors.append(
                    _(
                        "%(line)s: the cClassTrib of this note type is %(code)s.",
                        line=label,
                        code=required_code,
                    )
                )
            elif code in note_codes and note not in note_codes[code]:
                errors.append(
                    _(
                        "%(line)s: the cClassTrib %(code)s is only accepted in "
                        "%(notes)s.",
                        line=label,
                        code=code,
                        notes=", ".join(
                            f"{purpose_names[purpose]} {note_type}"
                            for purpose, note_type in note_codes[code]
                        ),
                    )
                )
            taxes = line.fiscal_tax_ids.filtered(
                lambda tax: tax.tax_domain in forbidden_domains
            )
            if taxes:
                errors.append(
                    _(
                        "%(line)s: this note type only informs IBS and CBS, remove "
                        "%(taxes)s.",
                        line=label,
                        taxes=", ".join(taxes.mapped("name")),
                    )
                )
        return errors

    def _check_nfe_item_references(self):
        """Check the item references (det/DFeReferenciado) of a return NF-e.

        SEFAZ does not check the item number against the original document,
        so a wrong reference is authorized: block it before sending.
        """
        self.ensure_one()
        if (
            self.edoc_purpose != EDOC_PURPOSE_DEVOLUCAO
            or self.issuer != DOCUMENT_ISSUER_COMPANY
        ):
            return
        errors = []
        references = set()
        issuers = set()
        for line in self.fiscal_line_ids:
            label = line.name or line.product_id.display_name
            related = line._get_ref_document_related()
            if not related:
                errors.append(_("%(line)s: set the referenced document.", line=label))
                continue
            key = related.document_key
            if not key:
                errors.append(
                    _(
                        "%(line)s: the referenced document has no access key.",
                        line=label,
                    )
                )
                continue
            item = line.ref_document_item
            if not 1 <= item <= 990:
                errors.append(
                    _(
                        "%(line)s: set the referenced item number (1 to 990).",
                        line=label,
                    )
                )
            elif (key, item) in references:
                errors.append(
                    _(
                        "%(line)s: item %(item)s of document %(key)s is already "
                        "referenced by another line.",
                        line=label,
                        item=item,
                        key=key,
                    )
                )
            references.add((key, item))
            # CNPJ/CPF of the issuer (VC02-40)
            issuers.add(key[6:20])
        if len(issuers) > 1:
            errors.append(_("All the referenced documents must have the same issuer."))
        if errors:
            raise UserError(
                _("Return NF-e item references:\n%(errors)s", errors="\n".join(errors))
            )

    def _serialize(self, edocs):
        edocs = super()._serialize(edocs)
        for record in self.filtered(filter_processador_edoc_nfe):
            record.flush_model()
            self.env.invalidate_all()
            inf_nfe = record._build_binding("nfe", "40")

            if (
                record.document_type == MODELO_FISCAL_NFCE
                and inf_nfe.ide.tpAmb == "2"
                and inf_nfe.det
            ):
                inf_nfe.det[
                    0
                ].prod.xProd = (
                    "NOTA FISCAL EMITIDA EM AMBIENTE DE HOMOLOGACAO - SEM VALOR FISCAL"
                )

            inf_nfe_supl = None

            if record.nfe40_infNFeSupl:
                inf_nfe_supl = record.nfe40_infNFeSupl._build_binding("nfe", "40")

            nfe = Nfe(
                infNFe=inf_nfe,
                infNFeSupl=inf_nfe_supl,
                signature=None,
            )
            edocs.append(nfe)

        return edocs

    def _edoc_processor(self):
        if not self.filtered(filter_processador_edoc_nfe):
            return super()._edoc_processor()

        self._check_nfe_environment()
        if nfelib_soap_transmission_enabled(self.env):
            return self._nfelib_edoc_processor()

        certificado = self.company_id._get_br_ecertificate()
        session = Session()
        session.verify = False

        params = {
            "transmissao": TransmissaoSOAP(certificado, session),
            "uf": self.company_id.state_id.ibge_code,
            "versao": self.nfe_version,
            "ambiente": self.nfe_environment,
        }

        if self.document_type == MODELO_FISCAL_NFE:
            params.update(
                envio_sincrono=self.company_id.nfe_enable_sync_transmission,
                contingencia=self.company_id.nfe_enable_contingency_ws,
            )
            return edoc_nfe(**params)

        if self.document_type == MODELO_FISCAL_NFCE:
            params.update(
                csc_token=self.company_id._get_nfce_csc_token(),
                csc_code=self.company_id.nfce_csc_code,
            )
            return edoc_nfce(**params)

    def _nfelib_edoc_processor(self):
        """Build the SOAP client from nfelib instead of erpbrasil.edoc."""
        self.ensure_one()
        certificate = self.company_id._get_br_certificate()
        common_params = {
            "ambiente": self.company_id.nfe_environment,
            "uf": self.company_id.state_id.ibge_code,
            # the core certificate stores the PFX as a base64 Binary while
            # brazil_fiscal_client's requests_pkcs12 adapter expects raw bytes.
            "pkcs12_data": base64.b64decode(certificate.content),
            "pkcs12_password": certificate.pkcs12_password,
            "wrap_response": True,
        }
        if self.document_type == MODELO_FISCAL_NFE:
            return NfeClient(
                **common_params,
                envio_sincrono=self.company_id.nfe_enable_sync_transmission,
                contingencia=self.company_id.nfe_enable_contingency_ws,
            )

        if self.document_type == MODELO_FISCAL_NFCE:
            return NfceClient(
                **common_params,
                csc_token=self.company_id._get_nfce_csc_token(),
                csc_code=self.company_id.nfce_csc_code,
            )

    def _check_nfe_environment(self):
        self.ensure_one()
        company_nfe_environment = self.company_id.nfe_environment
        if self.nfe_environment != company_nfe_environment:
            raise UserError(
                _(
                    f"Nf-e environment: {self.nfe_environment}"
                    " cannot be different from what is configured "
                    f"in the company: {company_nfe_environment}"
                )
            )

    def _document_export(self, pretty_print=True):
        result = super()._document_export()
        for record in self.filtered(filter_processador_edoc_nfe):
            record._prepare_payments_for_nfe()
            edoc = record.serialize()[0]
            xml_file = edoc.to_xml()
            # Delete previous authorization events in draft
            if (
                record.authorization_event_id
                and record.authorization_event_id.state == "draft"
            ):
                record.sudo().authorization_event_id.unlink()

            event_id = self.event_ids.create_event_save_xml(
                company_id=self.company_id,
                environment=(
                    EVENT_ENV_PROD if self.nfe_environment == "1" else EVENT_ENV_HML
                ),
                event_type="0",
                xml_file=xml_file,
                document_id=self,
            )
            record.authorization_event_id = event_id
            certificate = self.company_id._get_br_certificate()
            signed_xml = edoc.sign_xml(
                xml_file,
                certificate.with_context(bin_size=False).content,
                certificate.pkcs12_password,
                edoc.infNFe.Id,
            )
            self._validate_xml(signed_xml)
        return result

    def _before_document_send(self):
        # A schema validation failure at confirm time is stored in
        # ``xml_error_message`` and the base guard raises on it. When the
        # document is corrected afterwards that stored outcome is stale and the
        # guard would keep blocking an already valid document, forcing a manual
        # back-to-draft/confirm. Re-export only the documents that carry a
        # stored error, so their validation is refreshed before the guard in
        # ``super()`` decides. Documents without a stored error (the normal,
        # asynchronous-receipt and contingency send paths) are left untouched.
        for record in self.filtered(filter_processador_edoc_nfe):
            if record.xml_error_message:
                record._document_export()
        return super()._before_document_send()

    def _nfe_update_status_and_save_data(self, process):
        """
        Updates the NFe status based on the webservice response,
        handling different scenarios.
        """
        self.ensure_one()
        if nfelib_soap_transmission_enabled(self.env):
            return self._nfelib_update_status_and_save_data(process)

        force_change_status = False
        response = process.resposta
        webservice = process.webservice
        if hasattr(process, "protocolo"):
            inf_prot = process.protocolo.infProt
        else:
            # The ´nfeRetAutorizacaoLote´ webservice allows
            # querying a batch of NFe, therefore in this case the return of protNFe
            # is a list, but the localization only sends one NFe per batch.
            if webservice == "nfeRetAutorizacaoLote":
                inf_prot = response.protNFe[0].infProt
            else:
                inf_prot = response.protNFe.infProt
        nfe_proc_xml = getattr(process, "processo_xml", None)
        if nfe_proc_xml:
            nfe_proc_xml = nfe_proc_xml.decode()
        self._nfe_save_protocol(inf_prot, nfe_proc_xml)
        # For ´nfeConsultaNF´ webservice, the status is checked in the main response.
        # This is crucial because for canceled NFes, the current status does not
        # reflect the authorization protocol status.
        if webservice == "nfeConsultaNF":
            c_stat = response.cStat
            x_motivo = response.xMotivo
            force_change_status = True
        else:
            c_stat = inf_prot.cStat
            x_motivo = inf_prot.xMotivo
        # update document
        self.update(
            {
                "status_code": c_stat,
                "status_name": x_motivo,
            }
        )
        # change state
        state_map = {
            **dict.fromkeys(AUTORIZADO, SITUACAO_EDOC_AUTORIZADA),
            **dict.fromkeys(DENEGADO, SITUACAO_EDOC_DENEGADA),
            **dict.fromkeys(CANCELADO, SITUACAO_EDOC_CANCELADA),
        }
        state = state_map.get(c_stat, SITUACAO_EDOC_REJEITADA)
        self._change_state(state, force_change_status)
        if webservice != "nfeConsultaNF" and c_stat in NFE_DUPLICATE_CODES:
            self._nfe_process_duplicate(c_stat, x_motivo, process)

    @staticmethod
    def _nfe_normalize_digest(value):
        """Return the raw digest bytes from a base64 text or raw bytes value."""
        if not value:
            return None
        if isinstance(value, bytes):
            if len(value) in (20, 32):  # raw SHA-1 / SHA-256, as parsed by xsdata
                return value
            value = value.decode()
        try:
            return base64.b64decode(value.strip(), validate=True)
        except ValueError:
            return None

    def _nfe_xml_digest(self, xml):
        """Return the DigestValue of the signed NF-e of this document in `xml`."""
        self.ensure_one()
        if not xml:
            return None
        if isinstance(xml, str):
            xml = xml.encode()
        try:
            tree = etree.fromstring(xml)
        except etree.XMLSyntaxError:
            return None
        digests = tree.xpath(
            "//*[local-name()='NFe'][*[local-name()='infNFe'][@Id=$nfe_id]]"
            "/*[local-name()='Signature']//*[local-name()='DigestValue']/text()",
            nfe_id="NFe" + (self.document_key or "").replace("NFe", ""),
        )
        return self._nfe_normalize_digest(digests[0]) if digests else None

    def _nfe_process_duplicate(self, c_stat, x_motivo, process=None):
        """Handle the duplicate rejections 204 and 539.

        The protocol of another NF-e is never associated with this document.
        """
        self.ensure_one()
        if c_stat == NFE_DUPLICATE_DIFFERENT_KEY:
            match = NFE_XMOTIVO_KEY_RE.search(x_motivo or "")
            original_key = match.group(1) if match else _("not informed")
            self.message_post(
                body=_(
                    "SEFAZ rejection 539: the number and series of this document "
                    "were already used by another NF-e with access key %(key)s. "
                    "Its protocol is not associated with this document. "
                    "Check whether it is the same document before taking any "
                    "action.",
                    key=original_key,
                )
            )
            return False

        key = (self.document_key or "").replace("NFe", "")
        # sync: signed NF-e only in the request; async: in the saved enviNFe
        sent_xml = getattr(process, "envio_xml", None)
        local_digest = self._nfe_xml_digest(sent_xml)
        if not local_digest and self.send_file_id.datas:
            sent_xml = None
            local_digest = self._nfe_xml_digest(
                base64.b64decode(self.send_file_id.datas)
            )
        inf_prot = None
        try:
            consult = self._edoc_processor().consulta_documento(chave=key)
            response = consult.resposta
            if response.cStat in AUTORIZADO + DENEGADO and response.protNFe:
                inf_prot = response.protNFe.infProt
        except Exception as e:
            _logger.warning("NF-e %s: protocol query failed: %s", key, e)
        if (
            inf_prot
            and local_digest
            and inf_prot.chNFe == key
            and self._nfe_normalize_digest(inf_prot.digVal) == local_digest
        ):
            if sent_xml:
                if isinstance(sent_xml, bytes):
                    sent_xml = sent_xml.decode()
                self.authorization_event_id._save_event_file(sent_xml, "xml")
            self._nfe_response_add_proc(consult)
            self._nfe_update_status_and_save_data(consult)
            self.message_post(
                body=_(
                    "SEFAZ rejection 204: the access key %(key)s was already "
                    "authorized with the same digest as the XML sent by this "
                    "document. Protocol %(protocol)s was recovered.",
                    key=key,
                    protocol=inf_prot.nProt,
                )
            )
            return True
        self.message_post(
            body=_(
                "SEFAZ rejection 204: the access key %(key)s is already registered "
                "at SEFAZ, but its protocol could not be matched by digest to the "
                "XML sent by this document, so it was not associated. Check "
                "whether it is the same document before taking any action.",
                key=key,
            )
        )
        return False

    def _nfelib_update_status_and_save_data(self, process):
        """_nfe_update_status_and_save_data variant for the nfelib clients.

        The nfelib responses are xsdata bindings wrapped in a
        brazil_fiscal_client WrappedResponse: there is no `webservice` string,
        the protNFe of a batch is always a list and processo_xml is already str.
        """
        self.ensure_one()
        force_change_status = False
        response = process.resposta
        if hasattr(process, "protocolo"):
            inf_prot = process.protocolo.infProt
        else:
            # The ´nfeRetAutorizacaoLote´ webservice allows
            # querying a batch of NFe, therefore in this case the return of protNFe
            # is a list, but the localization only sends one NFe per batch.
            if isinstance(response.protNFe, list):
                inf_prot = response.protNFe[0].infProt
            else:
                inf_prot = response.protNFe.infProt

        nfe_proc_xml = getattr(process, "processo_xml", None)
        self._nfe_save_protocol(inf_prot, nfe_proc_xml)
        # For ´nfeConsultaNF´ webservice, the status is checked in the main response.
        # This is crucial because for canceled NFes, the current status does not
        # reflect the authorization protocol status.
        if webservice_is_consulta(process):
            c_stat = response.cStat
            x_motivo = response.xMotivo
            force_change_status = True
        else:
            c_stat = inf_prot.cStat
            x_motivo = inf_prot.xMotivo
        # update document
        self.update(
            {
                "status_code": c_stat,
                "status_name": x_motivo,
            }
        )
        # change state
        state_map = {
            **dict.fromkeys(AUTORIZADO, SITUACAO_EDOC_AUTORIZADA),
            **dict.fromkeys(DENEGADO, SITUACAO_EDOC_DENEGADA),
            **dict.fromkeys(CANCELADO, SITUACAO_EDOC_CANCELADA),
        }
        state = state_map.get(c_stat, SITUACAO_EDOC_REJEITADA)
        self._change_state(state, force_change_status)
        if not webservice_is_consulta(process) and c_stat in NFE_DUPLICATE_CODES:
            self._nfe_process_duplicate(c_stat, x_motivo, process)

    def _nfe_save_protocol(self, inf_prot, nfe_proc_xml=None):
        if not self.authorization_event_id:
            # TODO: create new event.
            pass
        protocol_date = tax_authority_date_to_utc(inf_prot.dhRecbto)
        self.authorization_event_id.set_done(
            status_code=inf_prot.cStat,
            response=inf_prot.xMotivo,
            protocol_date=protocol_date,
            protocol_number=inf_prot.nProt,
            file_response_xml=nfe_proc_xml,
        )

    def _validate_xml(self, xml_file):
        self.ensure_one()

        if not self.filtered(filter_processador_edoc_nfe):
            return super()._validate_xml(xml_file)

        erros = Nfe.schema_validation(xml_file)
        erros = "\n".join(erros)
        self.write({"xml_error_message": erros or False})

    def _after_document_authorize(self):
        self.ensure_one()
        if (
            self.document_type_id.code in [MODELO_FISCAL_NFE]
            and self.issuer == DOCUMENT_ISSUER_COMPANY
        ):
            try:
                self.make_pdf()
            except Exception as e:
                # Não devemos interromper o fluxo
                # E dar rollback em um documento
                # autorizado, podendo perder dados.
                # Se der problema que apareça quando
                # o usuário clicar no gerar PDF novamente.
                _logger.error(f"DANFE Error \n {e}")
        return super()._after_document_authorize()

    def _generate_key(self):
        if self.document_type_id.code not in [
            MODELO_FISCAL_NFE,
            MODELO_FISCAL_NFCE,
        ]:
            return super()._generate_key()

        for record in self.filtered(filter_processador_edoc_nfe):
            required_fields_gen_edoc = []
            if not record.company_id.vat:
                required_fields_gen_edoc.append("CNPJ/CPF")
            elif not record.company_id.state_id:
                required_fields_gen_edoc.append("State Company")
            elif not record.document_type_id:
                required_fields_gen_edoc.append("Document Type")
            elif not record.document_number:
                required_fields_gen_edoc.append("Document Number")
            elif not record.document_serie:
                required_fields_gen_edoc.append("Document Serie")

            for field in required_fields_gen_edoc:
                raise ValidationError(
                    _("To Generate EDoc Key, you need to fill the %s field.") % field
                )

            date = fields.Datetime.context_timestamp(record, record.document_date)
            chave_edoc = ChaveEdoc(
                ano_mes=date.strftime("%y%m").zfill(4),
                cnpj_cpf_emitente=record.company_id.vat,
                codigo_uf=(
                    record.company_id.state_id
                    and record.company_id.state_id.ibge_code
                    or ""
                ),
                forma_emissao=int(self.nfe_transmission),
                modelo_documento=record.document_type_id.code or "",
                numero_documento=record.document_number or "",
                numero_serie=record.document_serie or "",
                validar=False,
            )
            record.document_key = chave_edoc.chave

    def _nfe_consult_receipt(self):
        self.ensure_one()
        processor = self._edoc_processor()
        # Consult receipt and process the response
        rec_num = self.authorization_event_id.lot_receipt_number
        receipt_process = processor.consulta_recibo(numero=rec_num)
        if receipt_process.resposta.cStat == "104":  # Lote Processado
            self._nfe_response_add_proc(receipt_process)
        self._nfe_process_authorization(receipt_process)

    def _nfe_response_add_proc(self, ws_response_process):
        """
        Inject the final NF-e, tag `nfeProc`, into the response.
        """
        if nfelib_soap_transmission_enabled(self.env):
            return self._nfelib_response_add_proc(ws_response_process)

        xml_soap = ws_response_process.retorno.content
        tree_soap = etree.fromstring(xml_soap)
        prot_nfe_element = tree_soap.xpath(
            "//nfe:protNFe", namespaces=NFE_XML_NAMESPACE
        )[0]
        proc_nfe_xml = self._nfe_create_proc(prot_nfe_element)
        if proc_nfe_xml:
            # it is not always possible to create nfeProc.
            parser = XmlParser()
            nfe_proc = parser.from_string(proc_nfe_xml.decode(), NfeProc)
            ws_response_process.processo = nfe_proc
            ws_response_process.processo_xml = proc_nfe_xml

    def _nfelib_response_add_proc(self, ws_response_process):
        """_nfe_response_add_proc variant for the nfelib clients.

        The response already carries the parsed protNFe binding: no need to
        xpath it out of the raw SOAP envelope.
        """
        if isinstance(ws_response_process.resposta.protNFe, list):
            prot_nfe = ws_response_process.resposta.protNFe[0]
        else:
            prot_nfe = ws_response_process.resposta.protNFe
        proc_nfe_xml = self._nfe_create_proc(prot_nfe)
        if proc_nfe_xml:
            # it is not always possible to create nfeProc.
            parser = XmlParser()
            nfe_proc = parser.from_string(proc_nfe_xml, NfeProc)
            ws_response_process.processo = nfe_proc
            ws_response_process.processo_xml = proc_nfe_xml

    def _nfe_create_proc(self, prot_nfe_element):
        """
        Create the `nfeProc` XML by combining the NF-e and the authorization protocol.

        This method decodes the saved `enviNFe` message, extracts the <NFe> tag,
        and combines it with the provided authorization protocol element to create
        the `nfeProc` XML, which represents the finalized NF-e document.

        Args:
            prot_nfe_element: The XML element containing the authorization protocol.

        Returns:
            The assembled `nfeProc` XML, or None if the `send_file_id` data is not
            found.

        Note:
            Useful for recreating the final NF-e XML, as SEFAZ does not provide the
            complete XML upon consultation, only the authorization protocol.
        """
        self.ensure_one()

        if not self.send_file_id.datas:
            _logger.info(
                "NF-e data not found when trying to assemble the "
                "xml with the authorization protocol (nfeProc)"
            )
            return None

        processor = self._edoc_processor()

        # Extract the <NFe> tag from the `enviNFe` message, which represents the NF-e
        nfe_send_xml = base64.b64decode(self.send_file_id.datas)
        tree_envi_nfe = etree.fromstring(nfe_send_xml)
        element_nfe = tree_envi_nfe.xpath("//nfe:NFe", namespaces=NFE_XML_NAMESPACE)[0]
        proc_nfe_xml = processor.monta_nfe_proc(
            nfe=element_nfe, prot_nfe=prot_nfe_element
        )

        return proc_nfe_xml

    def _document_status(self):
        self.ensure_one()
        status = super()._document_status()
        if filter_processador_edoc_nfe(self):
            status = self.check_nfe_status_in_sefaz()
        return status

    def check_nfe_status_in_sefaz(self):
        """
        Checks the status and protocol of an NF-e against SEFAZ's database.
        It updates the NF-e status and saves the data if the NF-e is found
        with specific status codes.
        Returns the response status message.
        """

        def _is_nfe_found(c_stat):
            """
            Determines if the NF-e is registered in SEFAZ by analyzing the status code:
            - 100: NF-e authorized - found and valid.
            - 101: NF-e cancellation approved - found but cancelled.
            - 110: NF-e use denied - present but restricted.
            Returns True for these codes, indicating the NF-e's registration in SEFAZ.
            """
            return c_stat in ["100", "101", "110"]

        nfe_manager = self._edoc_processor()
        check_response = nfe_manager.consulta_documento(chave=self.document_key)
        status = check_response.resposta.xMotivo

        if _is_nfe_found(check_response.resposta.cStat):
            if not self.authorization_file_id:
                # There's no need to assemble and persist the NFe file (nfeproc)
                #  if it is already saved.
                self._nfe_response_add_proc(check_response)
            # Updates the information if it is inconsistent in the system.
            self._nfe_update_status_and_save_data(check_response)
        return status

    def _prepare_nfce_send(self):
        self.ensure_one()
        self._prepare_payments_for_nfce()
        self.nfe40_infNFeSupl = self.env["l10n_br_fiscal.document.supplement"].create(
            {
                "nfe40_qrCode": self.get_nfce_qrcode(),
                "nfe40_urlChave": self.get_nfce_qrcode_url(),
            }
        )

    def _eletronic_document_send(self):
        super()._eletronic_document_send()
        for record in self.filtered(filter_processador_edoc_nfe):
            if record.xml_error_message:
                return  # Skip

            # Allow processing if state is sending or if we are forcing retry
            if record.state_edoc not in [DOCUMENT_STATE_SENDING, DOCUMENT_STATE_OPEN]:
                return  # Skip

            if record.document_type == MODELO_FISCAL_NFCE:
                record._prepare_nfce_send()

            # If we have a receipt number, we are checking status (ASYNC)
            if (
                record.authorization_event_id
                and record.authorization_event_id.lot_receipt_number
            ):
                record._nfe_consult_receipt()
            else:
                # Otherwise we send
                record._nfe_send_for_authorization()

    def _nfe_send_for_authorization(self):
        """
        Serialize and send a NFe for authorizaion
        """
        if nfelib_soap_transmission_enabled(self.env):
            return self._nfelib_send_for_authorization()

        serialized_nfe = self.serialize()[0]
        nfe_manager = self._edoc_processor()
        authorization_response = None
        for service_response in nfe_manager.processar_documento(serialized_nfe):
            if service_response.webservice not in [
                "nfeAutorizacaoLote",
                "nfeRetAutorizacaoLote",
            ]:
                continue
            if service_response.webservice == "nfeAutorizacaoLote":
                if (
                    service_response.resposta.cStat in SERVICO_PARALIZADO
                    and self.document_type == MODELO_FISCAL_NFCE
                ):
                    # Offline contingency is only allowed for NFC-e (65)
                    self._update_nfce_for_offline_contingency()
                    return
                if service_response.resposta.infRec:
                    # Only ASYNC: The receipt is only applicable for asynchronous
                    # transmission.
                    self._nfe_process_send_asynchronous(service_response)
                    # Commit to secure receipt info for future queries.
                    in_testing = getattr(threading.current_thread(), "testing", False)
                    if not in_testing:
                        self.env.cr.commit()  # pylint: disable=invalid-commit

                    # Check if 'nfe_separate_async_process' is set in the company
                    # settings. If True, skip the receipt consultation in this
                    # transaction. The user will need to manually trigger the
                    # consultation later to obtain the usage protocol.
                    skip_consult_receipt = self.env.company.nfe_separate_async_process
                    if skip_consult_receipt:
                        break
                    else:
                        continue
            authorization_response = service_response
        if authorization_response:
            self._nfe_process_authorization(authorization_response)

    def _nfelib_send_for_authorization(self):
        """_nfe_send_for_authorization variant for the nfelib clients."""
        # NOTE: serialize is a bad meth name. use _build_binding?
        nfe_binding = self.serialize()[0]
        nfe_manager = self._edoc_processor()
        authorization_response = None
        for service_response in nfe_manager.processar_lote([nfe_binding]):
            if type(service_response.resposta) not in [
                RetEnviNfe,
                RetConsReciNfe,
            ]:
                continue
            if isinstance(service_response.resposta, RetEnviNfe):
                if (
                    service_response.resposta.cStat in SERVICO_PARALIZADO
                    and self.document_type == MODELO_FISCAL_NFCE
                ):
                    # Offline contingency is only allowed for NFC-e (65)
                    self._update_nfce_for_offline_contingency()
                    return
                if service_response.resposta.infRec:
                    # Only ASYNC: The receipt is only applicable for asynchronous
                    # transmission.
                    self._nfe_process_send_asynchronous(service_response)
                    # Commit to secure receipt info for future queries.
                    in_testing = getattr(threading.current_thread(), "testing", False)
                    if not in_testing:
                        # WTF
                        # see https://github.com/odoo/odoo/pull/216018
                        # https://github.com/odoo/odoo/pull/214199
                        self.env.cr.commit()  # pylint: disable=invalid-commit

                    # Check if 'nfe_separate_async_process' is set in the company
                    # settings. If True, skip the receipt consultation in this
                    # transaction. The user will need to manually trigger the
                    # consultation later to obtain the usage protocol.
                    skip_consult_receipt = self.env.company.nfe_separate_async_process
                    if skip_consult_receipt:
                        break
                    else:
                        continue
            authorization_response = service_response
        if authorization_response:
            self._nfe_process_authorization(authorization_response)

    def _nfe_process_send_asynchronous(self, send_process):
        self.authorization_event_id._save_event_file(
            send_process.envio_xml.decode("utf-8"), "xml"
        )
        self.authorization_event_id.lot_receipt_number = (
            send_process.resposta.infRec.nRec
        )
        self.state_edoc = DOCUMENT_STATE_SENDING

    def _nfe_process_authorization(self, authorization_process):
        """
        Processes the response to the authorization request (batch processing).
        This can be called the transmission result or the processing result
        of the NF-e batch submission message.

        The responses can be in two formats:
        - 'retEnviNFe' for synchronous.
        - 'retConsReciNFe' for asynchronous.
        """
        self.ensure_one()
        if authorization_process.resposta.cStat in LOTE_PROCESSADO:
            # Processes the individual result of each NF-e (protNFe).
            self._nfe_update_status_and_save_data(authorization_process)
        else:
            # Batch processing failure.
            self._change_state(SITUACAO_EDOC_REJEITADA)
            self.write(
                {
                    "status_code": authorization_process.resposta.cStat,
                    "status_name": authorization_process.resposta.xMotivo,
                }
            )

    def view_pdf(self):
        if not self.filtered(filter_nfe_pdf):
            return super().view_pdf()

        if self.document_type == MODELO_FISCAL_NFCE:
            return self.action_danfe_nfce_report()

        has_xml = self.authorization_file_id or self.original_xml_file_id
        if not has_xml or not self.file_report_id:
            self.make_pdf()
        return self._target_new_tab(self.file_report_id)

    def make_pdf(self):
        if not self.filtered(filter_nfe_pdf):
            return super().make_pdf()

        attachment_data = {
            "name": self.document_key + ".pdf",
            "res_model": self._name,
            "res_id": self.id,
            "mimetype": "application/pdf",
            "type": "binary",
        }
        report = self.env.ref("l10n_br_nfe.report_danfe")
        pdf_data = report._render_qweb_pdf(
            "main_template_danfe", self.fiscal_line_ids.document_id.ids
        )
        attachment_data["datas"] = base64.b64encode(pdf_data[0])
        file_pdf = self.file_report_id
        self.file_report_id = False
        file_pdf.unlink()

        self.file_report_id = self.env["ir.attachment"].create(attachment_data)

    # Reference/master data that is never auto-created during NFe imports:
    # it should already exist when the import runs.
    # Mirrors the match_or_create_m2o overrides that were actually present in
    # models/__init__.py (res_country.py was dead code and is therefore NOT
    # listed here: res.country creation was never forbidden).
    # NOTE: product.product is NOT part of this list on purpose: products are
    # still created by default (historical behaviour). _nfe_import_context()
    # adds it to the policy with the 'raise' action when the
    # allow_product_creation context key is False.
    NFE_IMPORT_FORBIDDEN_MODELS = [
        "res.country.state",
        "res.city",
        "uom.uom",
        "l10n_br_fiscal.cest",
        # the NFe only carries the unmasked code, and creating a reference row
        # from just that leaves `code` empty: NOT NULL, so the whole import
        # died on a ValidationError instead of importing the document
        "l10n_br_fiscal.ncm",
        "l10n_br_fiscal.tax.ipi.guideline",
    ]

    def _nfe_import_context(self, edoc_type):
        """Build the context with the appropriate spec import create policy.

        For supplier NFe imports (edoc_type='in'), we also forbid creating
        products to avoid accidental partial records. For the company's own
        NFe imports (edoc_type='out') or go-live scenarios, callers may pass a
        custom ``spec_create_allowed_models`` or
        ``spec_create_forbidden_models`` context key to override this default.

        Master data (country, state, city, UoM, CEST, IPI guideline) is always
        forbidden with the 'skip' action, whatever the direction: when no match
        is found the many2one is simply left unset, as before. This replaces
        the per model ``match_or_create_m2o`` overrides, which also applied to
        every direction.

        Product creation is controlled by the ``allow_product_creation``
        context key (default: False). When False, importing an unmapped product
        raises a UserError with diagnostic information. When True, products are
        auto-created as before.
        """
        ctx = {
            "tracking_disable": True,
            "edoc_type": edoc_type,
        }
        forbidden = {name: "skip" for name in self.NFE_IMPORT_FORBIDDEN_MODELS}
        if edoc_type == "in" and not self.env.context.get(
            "allow_product_creation", False
        ):
            # By default, forbid product creation and raise a clear error
            # so the user maps products in the wizard instead of getting
            # partial auto-created records.
            forbidden["product.product"] = "raise"
        ctx["spec_create_forbidden_models"] = forbidden
        return ctx

    def import_binding_nfe(self, binding, edoc_type="in", dry_run=False):
        if hasattr(binding, "NFe"):
            binding = binding.NFe
        document = (
            self.env["nfe.40.infnfe"]
            .with_context(**self._nfe_import_context(edoc_type))
            .build_from_binding("nfe", "40", binding.infNFe, dry_run=dry_run)
        )

        if edoc_type == "in" and document.company_id.vat != binding.infNFe.emit.CNPJ:
            document.fiscal_operation_type = "in"
            document.issuer = "partner"

        return document

    def _document_cancel(self, justificative):
        if self.document_type_id.code in [MODELO_FISCAL_NFE]:
            if not justificative or len(justificative) < 15:
                raise ValidationError(
                    _(
                        "Please enter a justification that is at least 15 characters "
                        "long."
                    )
                )
        result = super()._document_cancel(justificative)
        online_event = self.filtered(filter_processador_edoc_nfe)
        if online_event:
            online_event._nfe_cancel()
            online_event._make_cancelled_danfe()
        return result

    def _make_cancelled_danfe(self):
        """Regenerate the DANFE with the cancellation watermark.

        The stored DANFE was printed at the authorization, and view_pdf()
        does not print it again once the document is authorized.
        """
        self.ensure_one()
        if (
            self.document_type_id.code != MODELO_FISCAL_NFE
            or self.issuer != DOCUMENT_ISSUER_COMPANY
            or self.state_edoc != SITUACAO_EDOC_CANCELADA
        ):
            return
        try:
            self.make_pdf()
        except Exception:
            # The SEFAZ already accepted the cancellation: it must not be
            # rolled back because of the DANFE.
            _logger.exception(
                "Error printing the DANFE of the cancelled NF-e %s", self.document_key
            )

    def _need_compute_nfe_tags(self):
        if (
            self.state_edoc in [SITUACAO_EDOC_EM_DIGITACAO, SITUACAO_EDOC_A_ENVIAR]
            and self.document_type_id.code in [MODELO_FISCAL_NFE, MODELO_FISCAL_NFCE]
            and self.issuer == DOCUMENT_ISSUER_COMPANY
        ):
            return True
        else:
            return False

    def _nfe_cancel(self):
        self.ensure_one()
        processador = self._edoc_processor()

        if not self.authorization_protocol:
            raise UserError(_("Authorization Protocol Not Found!"))

        event_vals = {
            "chave": self.document_key,
            "protocolo_autorizacao": self.authorization_protocol,
            "justificativa": self.cancel_reason.replace("\n", "\\n"),
        }
        if nfelib_soap_transmission_enabled(self.env):
            event_vals["cnpj_cpf"] = nfelib_issuer_cnpj_cpf(self)
        evento = processador.cancela_documento(**event_vals)
        processo = processador.enviar_lote_evento(lista_eventos=[evento])
        # Gravamos o arquivo no disco e no filestore ASAP.

        self.cancel_event_id = self.event_ids.create_event_save_xml(
            company_id=self.company_id,
            environment=(
                EVENT_ENV_PROD if self.nfe_environment == "1" else EVENT_ENV_HML
            ),
            event_type="2",
            xml_file=processo.envio_xml.decode("utf-8"),
            document_id=self,
        )

        for retevento in processo.resposta.retEvento:
            if retevento.infEvento.cStat not in CANCELADO:
                mensagem = "Erro no cancelamento"
                mensagem += "\nCódigo: " + retevento.infEvento.cStat
                mensagem += "\nMotivo: " + retevento.infEvento.xMotivo
                raise UserError(mensagem)

            if retevento.infEvento.chNFe == self.document_key:
                if retevento.infEvento.cStat == CANCELADO_FORA_PRAZO:
                    self.state_fiscal = SITUACAO_FISCAL_CANCELADO_EXTEMPORANEO
                elif retevento.infEvento.cStat == CANCELADO_DENTRO_PRAZO:
                    self.state_fiscal = SITUACAO_FISCAL_CANCELADO

                self.state_edoc = SITUACAO_EDOC_CANCELADA
                self.cancel_event_id.set_done(
                    status_code=retevento.infEvento.cStat,
                    response=retevento.infEvento.xMotivo,
                    protocol_date=tax_authority_date_to_utc(
                        retevento.infEvento.dhRegEvento
                    ),
                    protocol_number=retevento.infEvento.nProt,
                    file_response_xml=processo.retorno.content.decode("utf-8"),
                )

    def _document_correction(self, justificative):
        result = super()._document_correction(justificative)
        online_event = self.filtered(filter_processador_edoc_nfe)
        if online_event:
            return online_event._nfe_correction(justificative) or result
        return result

    def action_document_correction(self):
        self.ensure_one()
        if self.document_type_id.code == MODELO_FISCAL_NFCE:
            raise UserError(
                _("The correction letter is not allowed for NFC-e documents.")
            )
        return super().action_document_correction()

    @api.model
    def _build_proc_evento_nfe(self, processo, retevento):
        """Assemble the procEventoNFe (signed event + retEvento) of an event.

        The tax authority only answers with the retEvento; the procEventoNFe
        is the file that proves the registration (the one that is sent to the
        recipient and that feeds the DACCE). Returns False when the signed
        event or its answer are not in the transmission result.
        """
        info = retevento.infEvento
        try:
            sent = etree.fromstring(processo.envio_xml)
            answer = etree.fromstring(processo.retorno.content)
        except (etree.XMLSyntaxError, ValueError, TypeError):
            return False
        ns = NFE_XML_NAMESPACE
        evento = sent.xpath(
            "//nfe:evento[nfe:infEvento/nfe:chNFe=$key"
            " and nfe:infEvento/nfe:tpEvento=$type]",
            namespaces=ns,
            key=info.chNFe,
            type=info.tpEvento,
        )
        ret_node = answer.xpath(
            "//nfe:retEvento[nfe:infEvento/nfe:chNFe=$key"
            " and nfe:infEvento/nfe:nProt=$protocol]",
            namespaces=ns,
            key=info.chNFe,
            protocol=info.nProt,
        )
        if not evento or not ret_node:
            return False
        namespace = ns["nfe"]
        proc = etree.Element(
            f"{{{namespace}}}procEventoNFe",
            nsmap={None: namespace},
            versao="1.00",
        )
        # Not pretty printed: the signature is calculated over the canonical
        # form of the infEvento.
        proc.append(deepcopy(evento[0]))
        proc.append(deepcopy(ret_node[0]))
        return etree.tostring(proc, encoding="unicode")

    def _nfe_correction(self, justificative):
        # A refusal is recorded, not raised: a rollback would lose the sent XML.
        self.ensure_one()
        justificative = self._normalize_correction_text(justificative)
        sequence = self._next_correction_sequence()
        processador = self._edoc_processor()

        event_vals = {
            "chave": self.document_key,
            "sequencia": sequence,
            "justificativa": justificative,
        }
        if nfelib_soap_transmission_enabled(self.env):
            event_vals["cnpj_cpf"] = nfelib_issuer_cnpj_cpf(self)
        evento = processador.carta_correcao(**event_vals)
        processo = processador.enviar_lote_evento(lista_eventos=[evento])
        # Gravamos o arquivo no disco e no filestore ASAP.
        event_id = self.event_ids.create_event_save_xml(
            company_id=self.company_id,
            environment=(
                EVENT_ENV_PROD if self.nfe_environment == "1" else EVENT_ENV_HML
            ),
            event_type="14",
            xml_file=processo.envio_xml.decode("utf-8"),
            document_id=self,
            sequence=sequence,
            justification=justificative,
        )
        file_response_xml = processo.retorno.content.decode("utf-8")
        resposta = processo.resposta

        retevento = None
        if resposta.cStat == LOTE_EVENTO_PROCESSADO:
            retevento = next(
                (
                    ret
                    for ret in resposta.retEvento or []
                    if ret.infEvento.chNFe == self.document_key
                ),
                None,
            )

        if retevento is None:
            # batch refused or no answer for this document: use the batch cStat
            status_code, response = resposta.cStat, resposta.xMotivo
            protocol_date = protocol_number = False
        else:
            info = retevento.infEvento
            status_code, response = info.cStat, info.xMotivo
            protocol_number = info.nProt or False
            protocol_date = tax_authority_date_to_utc(info.dhRegEvento)
            if status_code in EVENTO_RECEBIDO:
                # The registered event is stored as the procEventoNFe, the
                # file that the DACCE and the recipient need, not as the SOAP
                # envelope of the answer.
                file_response_xml = (
                    self._build_proc_evento_nfe(processo, retevento)
                    or file_response_xml
                )

        event_id.set_done(
            status_code=status_code,
            response=response,
            protocol_date=protocol_date,
            protocol_number=protocol_number,
            file_response_xml=file_response_xml,
        )

        if retevento is not None and status_code in EVENTO_RECEBIDO:
            return self._correction_notification(
                True,
                _(
                    "Sequence %(sequence)s, protocol %(protocol)s: %(response)s",
                    sequence=sequence,
                    protocol=protocol_number,
                    response=response,
                ),
            )

        message = _(
            "Correction letter %(sequence)s refused. Code: %(code)s. "
            "Reason: %(response)s",
            sequence=sequence,
            code=status_code,
            response=response,
        )
        self.message_post(body=message)
        return self._correction_notification(False, message)

    def _update_nfce_for_offline_contingency(self):
        self.write(
            {
                "nfe_transmission": "9",  # 9: contingência off-line (tpEmis)
                "nfe40_dhCont": fields.Datetime.now().strftime(
                    DEFAULT_SERVER_DATETIME_FORMAT
                ),
                "nfe40_xJust": "Sem comunicação com o servidor da Sefaz.",
                "document_key": False,
            }
        )
        # The access key carries tpEmis, so it must be rebuilt
        self._document_number()

    def get_nfce_qrcode(self):
        if self.document_type != MODELO_FISCAL_NFCE:
            return
        processador = self._edoc_processor()
        if self.nfe_transmission == "1":
            return processador.monta_qrcode(self.document_key)

        if nfelib_soap_transmission_enabled(self.env):
            certificate = self.company_id._get_br_certificate()
            edoc = self.serialize()[0]
            xml_file = edoc.to_xml()
            signed_xml = edoc.sign_xml(
                xml_file,
                base64.b64decode(certificate.content),
                certificate.pkcs12_password,
                edoc.infNFe.Id,
            )
            return processador._generate_qrcode_contingency(edoc, signed_xml)

        serialized_doc = self.serialize()[0]
        xml = processador.assina_raiz(serialized_doc, serialized_doc.infNFe.Id)
        return processador._generate_qrcode_contingency(serialized_doc, xml)

    def get_nfce_qrcode_url(self):
        if self.document_type != MODELO_FISCAL_NFCE:
            return

        if nfelib_soap_transmission_enabled(self.env):
            return self._edoc_processor().get_consulta_url()
        return self._edoc_processor().consulta_qrcode_url

    def _prepare_payments_for_nfce(self):
        for rec in self.filtered(lambda d: d.document_type == MODELO_FISCAL_NFCE):
            rec.nfe40_detPag.filtered(lambda p: p.nfe40_tPag == "99").write(
                {"nfe40_xPag": "Outros"}
            )

    def _prepare_payments_for_nfe(self):
        """Fill pag and cobr only when nothing filled them, as when this module
        runs without l10n_br_account_nfe: no payment (90) and, when the
        operation generates a financial amount, one installment due on issue.
        """
        for rec in self.filtered(
            lambda d: d.document_type == MODELO_FISCAL_NFE
            and not d.nfe40_detPag
            and not d.nfe40_dup
        ):
            values = {
                "nfe40_detPag": [
                    Command.create(
                        {
                            "nfe40_indPag": NFE_PAYMENT_INDICATOR_CASH,
                            "nfe40_tPag": NFE_PAYMENT_TYPE_NO_PAYMENT,
                            "nfe40_vPag": 0.0,
                        }
                    )
                ]
            }
            if rec.amount_financial_total and rec.edoc_purpose not in (
                EDOC_PURPOSE_DEVOLUCAO,
                EDOC_PURPOSE_AJUSTE,
            ):
                values["nfe40_dup"] = [
                    Command.create(
                        {
                            "nfe40_nDup": "001",
                            "nfe40_dVenc": fields.Date.context_today(
                                rec, rec.document_date
                            ),
                            "nfe40_vDup": rec.amount_financial_total,
                        }
                    )
                ]
            rec.sudo().write(values)

    def action_danfe_nfce_report(self):
        return (
            self.env["ir.actions.report"]
            .search(
                [("report_name", "=", "l10n_br_nfe.report_danfe_nfce")],
                limit=1,
            )
            .report_action(self, data=self._prepare_nfce_danfe_values())
        )

    def _prepare_nfce_danfe_values(self):
        date = fields.Datetime.context_timestamp(self, self.document_date).strftime(
            "%d/%m/%Y %H:%M:%S"
        )
        return {
            "company_ie": self.company_id.l10n_br_ie_code,
            "company_cnpj": self.company_id.vat_formatted_cnpj,
            "company_legal_name": self.company_id.legal_name,
            "company_name": self.company_id.name,
            "company_street": self.company_id.street,
            "company_number": self.company_id.street_number,
            "company_district": self.company_id.district,
            "company_city": self.company_id.city_id.display_name,
            "company_state": self.company_id.state_id.name,
            "partner_cpf": self.partner_id.vat or "",
            "lines": self._prepare_nfce_danfe_line_values(),
            "total_product_quantity": len(
                self.fiscal_line_ids.filtered(lambda line: line.product_id)
            ),
            "amount_total": self.fiscal_amount_total,
            "amount_discount_value": self.amount_discount_value,
            "amount_freight_value": self.amount_freight_value,
            "payments": self._prepare_nfce_danfe_payment_values(),
            "amount_change": self.nfe40_vTroco,
            "nfce_url": self.get_nfce_qrcode_url(),
            "document_key": self.document_key,
            "document_number": self.document_number,
            "document_serie": self.document_serie,
            "document_date": date,
            "authorization_protocol": self.authorization_protocol,
            "authorization_date": self.authorization_date
            and fields.Datetime.context_timestamp(
                self, self.authorization_date
            ).strftime("%d/%m/%Y %H:%M:%S"),
            "document_qrcode": self.get_nfce_qrcode(),
            "system_env": self.nfe40_tpAmb,
            "unformatted_amount_freight_value": self.amount_freight_value,
            "unformatted_amount_discount_value": self.amount_discount_value,
            "contingency": self.nfe_transmission != "1",
            "homologation_environment": self.nfe_environment == "2",
            **self._prepare_nfce_danfe_consumer_values(),
        }

    def _prepare_nfce_danfe_consumer_values(self):
        """Identification of the consumer, the same one sent in the XML tag dest."""
        consumer = self.nfe40_dest
        vat = re.sub(r"\W", "", consumer.vat or "")
        if not vat:
            return {
                "consumer_document": "",
                "consumer_document_type": "",
                "consumer_name": "",
            }
        return {
            "consumer_document": consumer.vat_formatted_cnpj or vat,
            "consumer_document_type": "CPF" if len(vat) == 11 else "CNPJ",
            "consumer_name": consumer.legal_name or consumer.name,
        }

    def _prepare_nfce_danfe_line_values(self):
        lines_list = []
        lines = self.fiscal_line_ids.filtered(lambda line: line.product_id)
        for index, line in enumerate(lines):
            product_id = line.product_id
            lines_list.append(
                {
                    "product_index": index + 1,
                    "product_default_code": product_id.default_code,
                    "product_name": product_id.name,
                    "product_quantity": line.quantity,
                    "product_uom": product_id.uom_name,
                    "product_unit_value": product_id.lst_price,
                    "product_unit_total": line.quantity * product_id.lst_price,
                }
            )
        return lines_list

    def _prepare_nfce_danfe_payment_values(self):
        payments_list = []
        for payment in self.nfe40_detPag:
            payments_list.append(
                {
                    "method": dict(FISCAL_PAYMENT_MODE)[payment.nfe40_tPag],
                    "value": payment.nfe40_vPag,
                }
            )
        return payments_list
