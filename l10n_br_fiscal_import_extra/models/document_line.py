# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import fields, models


class DocumentLine(models.Model):
    """Extra fields of imported utility/telco fiscal document lines."""

    _inherit = "l10n_br_fiscal.document.line"

    classification_code = fields.Char(
        string="Classification Code",
        help="Código de classificação do item (COD_CLASS in SPED C510/D510). "
        "Maps the prod/cClass tag of utility documents such as NF3e, NFAg, NFGas.",
    )
