# Copyright 2020 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging

from erpbrasil.base import misc
from lxml import etree

from odoo import api, fields, models

from odoo.addons.l10n_br_fiscal.constants.fiscal import TAX_FRAMEWORK_SIMPLES_ALL

_logger = logging.getLogger(__name__)


class DocumentLine(models.Model):
    _inherit = "l10n_br_fiscal.document.line"

    fiscal_deductions_value = fields.Monetary(
        string="Fiscal Deductions",
        default=0.0,
        compute="_compute_fiscal_deductions_value",
        store=True,
        readonly=False,
        precompute=True,
    )
    other_retentions_value = fields.Monetary(
        string="Other Retentions",
        default=0.0,
    )

    @api.depends("product_id", "product_id.fiscal_deductions_value")
    def _compute_fiscal_deductions_value(self):
        for line in self:
            if line.product_id and line.product_id.fiscal_deductions_value:
                line.fiscal_deductions_value = line.product_id.fiscal_deductions_value

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        # ``other_retentions_value`` has no placeholder of its own: it is meant
        # to be shown right after ``issqn_wh_value``, a field that only exists
        # in the line form through the fiscal fields injection (fiscal_taxes
        # page, see l10n_br_fiscal.document.line.mixin.inject_fiscal_fields,
        # already applied by super()._get_view here). We add it on the modern
        # ``_get_view`` flow.
        #
        # This used to live in a ``fields_view_get`` override, which the 16.0
        # web client never calls (get_views -> get_view -> _get_view): the
        # field had silently vanished from the NFS-e line form, and a bare
        # ``except Exception`` hid a missing anchor as a no-op. We now fail
        # loudly (diagnosable log) instead of swallowing the regression.
        if view_type == "form":
            anchors = arch.xpath("//field[@name='issqn_wh_value']")
            if anchors:
                anchors[0].addnext(
                    etree.fromstring('<field name="other_retentions_value"/>')
                )
            else:
                _logger.warning(
                    "l10n_br_nfse: cannot place 'other_retentions_value' on the "
                    "%s form view: the anchor field 'issqn_wh_value' is missing "
                    "from the injected fiscal line arch (fiscal_taxes page). The "
                    "field will not be shown on the NFS-e line form. Keep "
                    "'issqn_wh_value' in the injected line form.",
                    self._name,
                )
        return arch, view

    def _nfse_approximate_tax_burden_from_taxes(self):
        """Approximate tax burden of the service (Lei 12.741/2012), computed
        from the taxes of the line.

        This is what the pTotTrib group of the DPS needs on the layouts that do
        not declare the IBPT table as the source of the figures. The IBPT
        estimate by NBS, which the layouts declaring that source send, stays in
        the ``percentual_total_tributos_*`` keys of
        ``l10n_br_fiscal.document._prepare_dados_servico``: the two figures can
        differ for the same document.

        The two regimes are exclusive, so only the keys of the regime of the
        company carry a value, the others are 0.0. A company of the Simples
        Nacional informs the percentage of its range. The others inform the
        federal, state and municipal percentages: the federal one adds the
        withheld IRPJ, CSLL and INSS to PIS and COFINS, the municipal one is the
        ISSQN and a service has no state tax.
        """
        self.ensure_one()
        company = self.company_id
        if company.tax_framework in TAX_FRAMEWORK_SIMPLES_ALL:
            return {
                "simples": True,
                "simples_percent": company.simplified_tax_range_id.total_tax_percent,
                "federal_percent": 0.0,
                "state_percent": 0.0,
                "municipal_percent": 0.0,
            }
        return {
            "simples": False,
            "simples_percent": 0.0,
            "federal_percent": sum(
                self[fname] or 0.0
                for fname in (
                    "pis_percent",
                    "cofins_percent",
                    "irpj_percent",
                    "csll_percent",
                    "inss_percent",
                )
            ),
            "state_percent": 0.0,
            "municipal_percent": self.issqn_percent or 0.0,
        }

    def _nfse_ibscbs_complete(self):
        """Whether the line carries the data of the IBSCBS group of the NFS-e:
        the cClassTrib classification, the CST and the cIndOp operation
        indicator, all mandatory in the group."""
        self.ensure_one()
        return bool(
            self.tax_classification_id
            and self.operation_indicator_id
            and (self.ibs_cst_id or self.cbs_cst_id)
        )

    def _nfse_ibscbs_cst_code(self):
        """CST of the IBSCBS group: the IBS one, else the CBS one."""
        self.ensure_one()
        return (self.ibs_cst_id or self.cbs_cst_id).code

    def _prepare_line_service(self):
        ibscbs = self._nfse_ibscbs_complete()
        return {
            "valor_servicos": round(self.price_gross, 2),
            "valor_deducoes": round(self.fiscal_deductions_value, 2),
            "valor_pis": round(self.pis_value, 2) or round(self.pis_wh_value, 2),
            "valor_pis_retido": round(self.pis_wh_value, 2),
            "valor_cofins": round(self.cofins_value, 2)
            or round(self.cofins_wh_value, 2),
            "valor_cofins_retido": round(self.cofins_wh_value, 2),
            "valor_inss": round(self.inss_value, 2) or round(self.inss_wh_value, 2),
            "valor_inss_retido": round(self.inss_wh_value, 2),
            "valor_ir": round(self.irpj_value, 2) or round(self.irpj_wh_value, 2),
            "valor_ir_retido": round(self.irpj_wh_value, 2),
            "valor_csll": round(self.csll_value, 2) or round(self.csll_wh_value, 2),
            "valor_csll_retido": round(self.csll_wh_value, 2),
            "iss_retido": "1" if self.issqn_wh_percent else "2",
            "valor_iss": round(self.issqn_value, 2),
            "valor_iss_retido": round(self.issqn_wh_value, 2),
            "outras_retencoes": round(self.other_retentions_value, 2),
            "base_calculo": round(self.issqn_base, 2) or round(self.issqn_wh_base, 2),
            "aliquota": (self.issqn_percent / 100) or (self.issqn_wh_percent / 100),
            "valor_liquido_nfse": round(self.amount_taxed, 2),
            "item_lista_servico": self.service_type_id.code
            and self.service_type_id.code.replace(".", ""),
            "codigo_tributacao_nacional": self.national_taxation_code_id.code or None,
            "codigo_tributacao_municipio": self.city_taxation_code_id.code or None,
            "municipio_prestacao_servico": self.issqn_fg_city_id.ibge_code or "",
            "discriminacao": str(self.name[:2000] or ""),
            "codigo_cnae": misc.punctuation_rm(self.cnae_id.code) or None,
            "codigo_nbs": self.nbs_id.code or "",
            "codigo_nbs_unmasked": self.nbs_id.code_unmasked or "",
            # no default code: an incomplete IBSCBS group is invalid
            "codigo_indicador_operacao": (
                self.operation_indicator_id.code if ibscbs else None
            ),
            "ibs_cbs_classificacao_tributaria": (
                self.tax_classification_id.code if ibscbs else None
            ),
            "ibs_cbs_situacao_tributaria": (
                self._nfse_ibscbs_cst_code() if ibscbs else None
            ),
            "ibs_cbs_base_calculo": round(self.cbs_base, 2) or round(self.ibs_base, 2),
            "valor_desconto_incondicionado": round(self.discount_value, 2),
            "ibs_uf_aliquota": round(self.ibs_percent, 2) if self.ibs_percent else None,
            "ibs_mun_aliquota": 0.0,
            "cbs_aliquota": round(self.cbs_percent, 2) if self.cbs_percent else None,
            "ibs_uf_valor": round(self.ibs_value, 2) if self.ibs_value else None,
            "ibs_mun_valor": 0.0,
            "cbs_valor": round(self.cbs_value, 2) if self.cbs_value else None,
            "ibs_uf_percentual_diferimento": round(self.ibs_reduction, 2),
            "cbs_percentual_diferimento": round(self.cbs_reduction, 2),
            "situacao_tributaria_pis": self.pis_cst_code or "",
            "situacao_tributaria_cofins": self.cofins_cst_code or "",
            "base_calculo_pis": round(self.pis_base, 2) or round(self.pis_wh_base, 2),
            "base_calculo_cofins": round(self.cofins_base, 2)
            or round(self.cofins_wh_base, 2),
            "aliquota_pis": round(self.pis_percent, 2) or round(self.pis_wh_percent, 2),
            "aliquota_cofins": round(self.cofins_percent, 2)
            or round(self.cofins_wh_percent, 2),
            "aliquota_csll": round(self.csll_percent, 2)
            or round(self.csll_wh_percent, 2),
            "aliquota_ir": round(self.irpj_percent, 2)
            or round(self.irpj_wh_percent, 2),
            "aliquota_inss": round(self.inss_percent, 2)
            or round(self.inss_wh_percent, 2),
            "aliquota_icms": round(self.icms_percent, 2) if self.icms_percent else 0.0,
            "base_calculo_csll": round(self.csll_base, 2)
            or round(self.csll_wh_base, 2),
            "base_calculo_ir": round(self.irpj_base, 2) or round(self.irpj_wh_base, 2),
            "base_calculo_inss": round(self.inss_base, 2)
            or round(self.inss_wh_base, 2),
            "base_calculo_icms": round(self.icms_base, 2) if self.icms_base else 0.0,
            "tipo_retencao_pis_cofins": (
                "1" if (self.pis_wh_value or self.cofins_wh_value) else "2"
            ),
        }
