# Copyright 2026 KMEE INFORMATICA LTDA - Luis Felipe Mileo <mileo@kmee.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import fields, models

from ..constants.fiscal import FINAL_CUSTOMER


class FiscalTestDocument(models.Model):
    """Business document with a fiscal operation, parent of the test lines."""

    _name = "l10n_br_fiscal.test.doc"
    _description = "Fiscal Test Document"

    name = fields.Char()

    fiscal_operation_id = fields.Many2one(comodel_name="l10n_br_fiscal.operation")

    ind_final = fields.Selection(selection=FINAL_CUSTOMER)

    line_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.test.line",
        inverse_name="doc_id",
        copy=True,
    )


class FiscalTestLine(models.Model):
    """Line that declares its parent: the operation comes from the document."""

    _name = "l10n_br_fiscal.test.line"
    _inherit = "l10n_br_fiscal.document.line.mixin"
    _description = "Fiscal Test Line"
    _fiscal_operation_parent_field = "doc_id"

    doc_id = fields.Many2one(comodel_name="l10n_br_fiscal.test.doc")

    quantity = fields.Float()

    # a line that is not a fiscal item (like a section of a sale order)
    is_note = fields.Boolean()

    def _get_document(self):
        self.ensure_one()
        return self.doc_id

    def _get_lines_with_parent_fiscal_operation(self):
        return (
            super()
            ._get_lines_with_parent_fiscal_operation()
            .filtered(lambda line: not line.is_note)
        )


class FiscalTestFreeLine(models.Model):
    """Line that declares no parent: the operation is a plain field."""

    _name = "l10n_br_fiscal.test.free.line"
    _inherit = "l10n_br_fiscal.document.line.mixin"
    _description = "Fiscal Test Line Without Parent"

    doc_id = fields.Many2one(comodel_name="l10n_br_fiscal.test.doc")

    quantity = fields.Float()

    def _get_document(self):
        self.ensure_one()
        return self.doc_id
