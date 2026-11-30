# Copyright 2026 Akretion - Raphaël Valyi <raphael.valyi@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import fields, models


class EsocialRubrica(models.Model):
    """Rubrica (S-1010) — the business catalogue behind the S-1010 event.

    This model is deliberately NOT a payroll model: it holds only what the
    eSocial layout needs, and no computation whatsoever. It is the stable
    counterpart of ``hr.salary.rule`` of the OCA ``payroll`` module, designed so
    that a future glue module (``l10n_br_esocial_payroll``) can map one onto the
    other without any data migration:

    * the natural key is ``code`` (``codRubr``, unique per company), which is
      exactly what ``hr.salary.rule.code`` carries;
    * the descriptive fields that both models have keep the same meaning
      (``name``, ``active``, ``company_id``);
    * everything else (``nat_rubr``, ``tp_rubr``, the incidence codes, the
      validity period) is eSocial-only, so it must not be faked on
      ``hr.salary.rule`` nor pulled from it.

    The glue module therefore does NOT depend on this one being an inheritance
    of ``hr.salary.rule``; it simply adds the link on ITS side::

        class HrSalaryRule(models.Model):
            _inherit = "hr.salary.rule"
            l10n_br_esocial_rubrica_id = fields.Many2one(
                "l10n_br_esocial.rubrica", compute="_compute_rubrica", store=True
            )

    or, symmetrically, a ``salary_rule_id`` added to the rubrica by the glue.
    Declaring ``_name = "hr.salary.rule"`` HERE instead would collide with the
    ``payroll`` module (two definitions of one model) and would claim payroll
    semantics this module does not implement.

    The S-1010 *event* is the transmitted snapshot of a rubrica for a validity
    period (``ini_valid``/``fim_valid``); this record is what you maintain.
    """

    _name = "l10n_br_esocial.rubrica"
    _description = "eSocial Rubrica (S-1010)"
    _order = "code"
    _rec_name = "code"

    code = fields.Char(
        string="Código",
        required=True,
        index=True,
        help="codRubr: código atribuído pelo empregador, único por empresa.",
    )
    name = fields.Char(string="Descrição", required=True, help="Descrição da rubrica.")
    ide_tab_rubr = fields.Char(
        string="Identificador da tabela",
        required=True,
        help="ideTabRubr: identificador da tabela de rubricas do empregador.",
    )
    nat_rubr = fields.Char(
        string="Natureza",
        required=True,
        help="natRubr: natureza da rubrica (Tabela 3 do eSocial).",
    )
    tp_rubr = fields.Selection(
        selection=[("1", "Rendimento"), ("2", "Dedução"), ("3", "Informativa")],
        string="Tipo",
        required=True,
        help="tpRubr: tipo da rubrica (Tabela 3 do eSocial).",
    )
    cod_inc_cp = fields.Char(string="Incidência CP", help="codIncCP.")
    cod_inc_irrf = fields.Char(string="Incidência IRRF", help="codIncIRRF.")
    cod_inc_fgts = fields.Char(string="Incidência FGTS", help="codIncFGTS.")
    cod_inc_cprp = fields.Char(string="Incidência CPRP", help="codIncCPRP.")
    cod_inc_pis_pasep = fields.Char(
        string="Incidência PIS/PASEP", help="codIncPisPasep."
    )
    ini_valid = fields.Char(string="Início da validade", help="iniValid (AAAA-MM).")
    fim_valid = fields.Char(string="Fim da validade", help="fimValid (AAAA-MM).")
    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Empresa",
        required=True,
        default=lambda self: self.env.company,
        index=True,
    )
    active = fields.Boolean(default=True)

    _sql_constraints = [
        (
            "code_company_uniq",
            "unique(company_id, code)",
            "O código da rubrica deve ser único por empresa.",
        )
    ]
