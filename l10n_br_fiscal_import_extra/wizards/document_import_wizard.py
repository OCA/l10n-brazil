# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

"""Import wizard specialization for the extra fiscal documents.

This module only depends on l10n_br_fiscal: it imports the XML as an
l10n_br_fiscal.document (issuer='partner', imported_document=True,
state_edoc=em_digitacao), following the pattern validated in
l10n_br_fiscal/tests/test_document_imported.py (declared tax values
survive compute untouched thanks to the _is_imported() guard).

When l10n_br_account is ALSO installed, its own wizard extension
(action_import_and_open_move) works on top of this flow unchanged and
generates the vendor bill from the imported fiscal document — that is
the loose coupling; no hard dependency on account here.
"""

import logging

from odoo import Command, _, api, models
from odoo.exceptions import UserError

from ..models.importers import IMPORTERS

_logger = logging.getLogger(__name__)


class DocumentImportWizard(models.TransientModel):
    _inherit = "l10n_br_fiscal.document.import.wizard"

    @api.model
    def _detect_binding(self, binding):
        """Dispatch on the nfelib binding root class name (tag sniffing).

        IMPORTERS maps binding root class names ("Nf3E", "Nfag", ...) to
        their importer classes. Unknown classes fall back to the other
        specialized importers (NFe...) through super().
        """
        importer = IMPORTERS.get(type(binding).__name__)
        if importer:
            return self._detect_document_type(importer.document_type_code)
        return super()._detect_binding(binding)

    def _extract_binding_data(self, binding):
        # TODO: when the binding is handled by an IMPORTERS importer:
        #   - importer.parse_key(key): set document_key (raw 44 digits),
        #     document_number/document_serie (strip leading zeros),
        #     issuer_cnpj, issuer_partner_id via _search_partner (the
        #     erpbrasil detectar_chave_edoc rejects these modelos, do not
        #     use it). Follow base wizard conventions: self.document_key
        #     holds the raw key; _find_existing_document already compares
        #     with replace(" ", "").
        #   - _destination_partner_from_binding: dest partner/name/cnpj.
        #   - amount_total, nat_op (ide has no natOp here; leave empty).
        #   - fiscal_operation_id: _find_fiscal_operation(most_common_cfop,
        #     None, self.fiscal_operation_type) when lines have CFOPs;
        #     NFAg has no CFOP -> leave empty and let the user pick.
        #   - _create_imported_products_by_xml: generic wizard lines from
        #     importer.line_vals(binding): match product by supplierinfo
        #     code then default_code, uom via importer.umed_uom_map then
        #     _match_uom_by_code fallback.
        return super()._extract_binding_data(binding)

    def _create_edoc_from_file(self):
        # TODO: when handled by an IMPORTERS importer:
        #   - binding = self._parse_file()
        #   - vals = importer.document_vals(binding) -> create the
        #     l10n_br_fiscal.document with:
        #       issuer = "partner" (or "company" if own emission),
        #       imported_document = True,
        #       document_type_id, company_id, partner_id (issuer partner),
        #       fiscal_operation_id = self.fiscal_operation_id,
        #       document_key/number/serie/date from the key + ide,
        #       edoc_purpose from the finXXX tag (EDOC_PURPOSE codes),
        #       the extra fields (consumption_class_code, ...),
        #       state_edoc stays default (em_digitacao).
        #   - lines: Command.create with resolved values:
        #       name, product_id, uom_id, quantity, price_unit,
        #       cfop_id (search by code, counterpart for inbound via
        #       _counterpart_cfop_code), icms_cst_id/pis_cst_id/
        #       cofins_cst_id (search l10n_br_fiscal.cst by code +
        #       tax_domain), the declared *_base/*_percent/*_value fields,
        #       classification_code, fiscal_operation_id/
        #       fiscal_operation_line_id.
        #     NO fiscal tax m2o matching for now: _update_imported_tax_
        #     amounts falls back to the tax group of each *_value domain,
        #     so amounts compute correctly from declared values alone.
        #   - attach the original XML on original_xml_file_id like
        #     l10n_br_nfe does.
        return super()._create_edoc_from_file()


class DocumentImportWizardLine(models.TransientModel):
    """Extra fiscal document specialization of the generic import line."""

    _inherit = "l10n_br_fiscal.document.import.wizard.line"

    # TODO: add fields if needed (utility docs have no uTrib split nor
    # ICMS/IPI preview taxes — the generic base may be enough).
