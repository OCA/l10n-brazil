# Copyright 2020 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from erpbrasil.base import misc

from odoo import models


class ResPartner(models.Model):
    _inherit = "res.partner"

    def _prepare_service_provider(self, country_id):
        if self.is_company:
            tomador_cnpj = misc.punctuation_rm(self.cnpj_cpf or "")
            tomador_cpf = None
        else:
            tomador_cnpj = None
            tomador_cpf = misc.punctuation_rm(self.cnpj_cpf or "")
        partner_cep = misc.punctuation_rm(self.zip)

        if self.country_id.id != country_id:
            address_invoice_state_code = "EX"
            address_invoice_city_code = int("9999999")
            address_invoice_city_description = (
                self.city or self.city_id.name or "EXTERIOR"
            )
            tomador_cnpj = "99999999999" if tomador_cnpj else None
            tomador_cpf = "99999999999" if tomador_cpf else None
            nif = self.vat
            if not nif:
                nif_motivo_ausencia = self.nif_motive_absence
            else:
                nif_motivo_ausencia = None

        else:
            address_invoice_state_code = self.state_id.code
            address_invoice_city_code = int(self.city_id.ibge_code)
            address_invoice_city_description = self.city_id.name
            nif = None
            nif_motivo_ausencia = None

        if self.email:
            email = self.email
        else:
            email = None

        return {
            "cnpj": tomador_cnpj,
            "cpf": tomador_cpf,
            "email": email,
            "inscricao_municipal": misc.punctuation_rm(self.l10n_br_im_code or "")
            or None,
            "inscricao_estadual": misc.punctuation_rm(self.l10n_br_ie_code or "")
            or None,
            # the legal name is hidden for a partner abroad: fall back on the name
            "razao_social": (self.legal_name or self.name or "")[:60],
            "endereco": str(self.street_name or self.street or ""),
            "numero": self.street_number or "",
            "bairro": str(self.district or "Sem Bairro"),
            "codigo_municipio": address_invoice_city_code,
            "descricao_municipio": address_invoice_city_description,
            "uf": address_invoice_state_code,
            "municipio": self.city or None,
            "cep": partner_cep.zfill(8),
            "nif": nif,
            "nif_motivo_ausencia": nif_motivo_ausencia,
        }
