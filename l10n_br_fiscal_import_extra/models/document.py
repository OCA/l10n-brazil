# Copyright (C) 2026 Akretion (Raphaël Valyi <raphael.valyi@akretion.com.br>)
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from odoo import _, fields, models
from odoo.exceptions import ValidationError


class Document(models.Model):
    """Extra fields of imported utility/telco fiscal documents.

    These are plain hand-written fields (no spec_driven_model mixin): the
    full XSD structure is intentionally NOT reproduced here. Only the
    fields consumed by the SPED reports (l10n_br_sped_efd_icms_ipi C500
    series) and a few useful bookkeeping ones are added. The codes are
    stored as Char exactly as declared in the XML so the SPED map picks
    them up verbatim.

    A future full-blown spec module (e.g. for a company emitting NF3e)
    would add its own prefixed spec fields independently and would not
    conflict with these plain fields.
    """

    _inherit = "l10n_br_fiscal.document"

    def _check_key_layout(self):
        """Validate utility keys without erpbrasil's unsupported modelos."""
        utility_types = {"62", "66", "75", "76"}
        if self.document_type not in utility_types:
            return super()._check_key_layout()
        key = (self.document_key or "").replace(" ", "")
        if len(key) != 44 or not key.isdigit() or key[20:22] != self.document_type:
            raise ValidationError(_("Invalid utility fiscal document access key."))
        return None

    # Energy documents (NF3e model 66, and SPED C500 records) ----------

    consumption_class_code = fields.Char(
        string="Consumption Class",
        help="Código da classe de consumo (COD_CONS in SPED C500). "
        "Maps the acessante/tpClasse tag of the NF3e.",
    )

    connection_type = fields.Char(
        string="Connection Type",
        help="Tipo de ligação: 1-Monofásica, 2-Bifásica, 3-Trifásica "
        "(TP_LIGACAO in SPED C500). Maps the acessante/tpFase tag of the NF3e.",
    )

    tension_group_code = fields.Char(
        string="Tension Group",
        help="Código do grupo de tensão (COD_GRUPO_TENSAO in SPED C500). "
        "Maps the acessante/tpGrpTensao tag of the NF3e.",
    )

    injected_energy = fields.Float(
        string="Injected Energy",
        help="Quantidade de energia elétrica injetada na rede "
        "(ENER_INJET in SPED C500).",
    )

    other_deductions = fields.Float(
        string="Other Deductions",
        help="Outras deduções (OUTRAS_DED in SPED C500).",
    )

    # SPED C500/D500 amount complements ---------------------------------

    amount_untaxed_services = fields.Monetary(
        string="Untaxed Services Amount",
        help="Valor total dos serviços não-tributados pelo ICMS "
        "(VL_SERV_NT in SPED C500/D500).",
    )

    amount_third_party = fields.Monetary(
        string="Third Party Amount",
        help="Valores cobrados em nome de terceiros (VL_TERC in SPED C500/D500).",
    )

    # Billing data (gFat group of utility documents) ---------------------

    billing_competence = fields.Char(
        string="Billing Competence",
        help="Competência da fatura (gFat/CompetFat), format MM/YYYY.",
    )

    billing_number = fields.Char(
        string="Billing Number",
        help="Número da fatura (gFat/nFat).",
    )

    billing_due_date = fields.Date(
        string="Billing Due Date",
        help="Data de vencimento da fatura (gFat/dVencFat).",
    )

    utility_contract = fields.Char(
        string="Utility Contract",
        help="Identificador do contrato/ligação (idAcesso of the NF3e acessante, "
        "or the corresponding group of the other utility documents).",
    )
