# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import api, fields, models

from ..tools.vat import vat_digits


class DfeDocument(models.Model):
    _inherit = "l10n_br_fiscal_dfe.document"

    emitter_vat_digits = fields.Char(
        compute="_compute_emitter_vat_digits",
        store=True,
        index=True,
        help="Issuer CNPJ or CPF digits used to restrict DF-e visibility.",
    )

    @api.depends("vat", "access_key")
    def _compute_emitter_vat_digits(self):
        for record in self:
            digits = vat_digits(record.vat)
            if not digits:
                key = record.access_key or ""
                # NF-e and CT-e keys carry the issuer CNPJ in positions 6-20.
                # NFS-e national keys do not follow that layout, so they rely
                # on the vat field filled from the XML.
                if len(key) == 44:
                    digits = key[6:20]
            record.emitter_vat_digits = digits or False
