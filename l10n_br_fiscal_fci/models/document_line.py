# Copyright (C) 2026  Renato Lima - Akretion <renato.lima@akretion.com.br>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import models

from ..constants import FCI_ICMS_ORIGINS


class DocumentLine(models.Model):
    _inherit = "l10n_br_fiscal.document.line"

    #################################################
    # NF-e tag: nFCI
    # Grupo I07. Produtos e Serviços / Grupo Diversos
    #################################################

    def _export_value_nfe40_nFCI(self, class_obj, field_spec, export_value=None):
        """Return the FCI control number of the goods, NF-e field nFCI.

        Per tag export hook of spec_driven_model, called when l10n_br_nfe is
        installed: l10n_br_nfe does not depend on this module. A number
        already in the line (e.g. of an imported NF-e) is kept, otherwise it
        is the last FCI control number of the product in the company, for
        the national goods with import content.
        """
        self.ensure_one()
        value = self.nfe40_nFCI
        if not value and self.product_id and self.icms_origin in FCI_ICMS_ORIGINS:
            value = (
                self.env["l10n_br_fiscal.fci"]
                ._get_last_fci(self.product_id, self._get_company())
                .fci_code
            )
        return (value or "").strip() or False
