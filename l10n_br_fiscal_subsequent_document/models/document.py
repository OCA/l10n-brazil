# Copyright 2019 KMEE INFORMATICA LTDA
# License AGPL-3 or later (http://www.gnu.org/licenses/agpl)

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_br_fiscal_edi.constants.fiscal import (
    DOCUMENT_STATE_AUTHORIZED,
)


class Document(models.Model):
    _inherit = "l10n_br_fiscal.document"

    document_subsequent_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.subsequent.document",
        inverse_name="source_document_id",
        compute="_compute_document_subsequent_ids",
        store=True,
        readonly=False,
    )

    document_subsequent_generated = fields.Boolean(
        string="Subsequent documents generated?",
        compute="_compute_document_subsequent_generated",
        default=False,
    )

    @api.depends("fiscal_operation_id")
    def _compute_document_subsequent_ids(self):
        for document in self:
            performed = document.document_subsequent_ids.filtered("operation_performed")
            commands = [
                fields.Command.delete(subsequent.id)
                for subsequent in document.document_subsequent_ids - performed
            ]
            commands.extend(
                fields.Command.create(
                    {
                        "subsequent_operation_id": subsequent_operation.id,
                        "fiscal_operation_id": (
                            subsequent_operation.subsequent_operation_id.id
                        ),
                    }
                )
                for subsequent_operation in (
                    document.fiscal_operation_id.operation_subsequent_ids
                    - performed.subsequent_operation_id
                )
            )
            document.document_subsequent_ids = commands

    def _prepare_referenced_subsequent(self, doc_referenced):
        self.ensure_one()
        return {
            "document_id": self.id,
            "document_related_id": doc_referenced.id,
            "document_type_id": doc_referenced.document_type_id.id,
            "document_serie": doc_referenced.document_serie,
            "document_number": doc_referenced.document_number,
            "document_date": doc_referenced.document_date,
            "document_key": doc_referenced.document_key,
        }

    def _document_reference(self, documents_referenced):
        self.ensure_one()
        for doc_referenced in documents_referenced:
            # a step of the generation, also run for the plain fiscal user
            self.env["l10n_br_fiscal.document.related"].sudo().create(
                self._prepare_referenced_subsequent(doc_referenced)
            )

    @api.depends("document_subsequent_ids.subsequent_document_id")
    def _compute_document_subsequent_generated(self):
        for document in self:
            if not document.document_subsequent_ids:
                document.document_subsequent_generated = False
            else:
                document.document_subsequent_generated = all(
                    subsequent_id.operation_performed
                    for subsequent_id in document.document_subsequent_ids
                )

    def _generates_subsequent_operations(self):
        for record in self.filtered(lambda doc: not doc.document_subsequent_generated):
            for subsequent_id in record.document_subsequent_ids.filtered(
                lambda doc_sub: doc_sub._confirms_document_generation()
            ):
                if record.state_edoc != DOCUMENT_STATE_AUTHORIZED:
                    subsequent_id.generate_subsequent_document()
                    continue
                # the source is already authorized: an error in the generation
                # must not roll back the authorization recorded with it
                try:
                    with self.env.cr.savepoint():
                        subsequent_id.generate_subsequent_document()
                except UserError as error:
                    record.message_post(
                        body=_(
                            "The subsequent document of the operation %(operation)s "
                            "was not generated: %(error)s",
                            operation=subsequent_id.fiscal_operation_id.display_name,
                            error=str(error),
                        )
                    )

    def _before_document_cancel(self):
        if any(
            document.state_edoc == DOCUMENT_STATE_AUTHORIZED
            for document in self.document_subsequent_ids.mapped(
                "subsequent_document_id"
            )
        ):
            raise UserError(
                _(
                    "Canceling the document is not allowed: one or more "
                    "subsequent documents have already been authorized."
                )
            )
        return super()._before_document_cancel()

    def write(self, vals):
        # The FSM of l10n_br_fiscal_edi moves state_edoc through the ORM, so
        # every transition passes here.
        result = super().write(vals)
        if "state_edoc" in vals:
            self._generates_subsequent_operations()
        return result
