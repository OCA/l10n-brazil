# Copyright (C) 2009 - TODAY Renato Lima - Akretion
# Copyright (C) 2014  KMEE - www.kmee.com.br
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import re

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError

from ..constants.fiscal import SITUACAO_EDOC_INUTILIZADA


class InvalidateNumber(models.Model):
    _name = "l10n_br_fiscal.invalidate.number"
    _description = "Invalidate Number"

    name = fields.Char(
        compute="_compute_name",
        store=True,
        index=True,
    )

    date = fields.Date(
        default=fields.Date.today,
        readonly=True,
    )

    company_id = fields.Many2one(
        comodel_name="res.company",
        readonly=True,
        default=lambda self: self.env.company.id,
        required=True,
        states={"draft": [("readonly", False)]},
    )

    document_type_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document.type",
        required=True,
        readonly=True,
        states={"draft": [("readonly", False)]},
    )

    document_electronic = fields.Boolean(
        related="document_type_id.electronic", string="Electronic?", readonly=True
    )

    document_serie_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document.serie",
        domain="""[('active', '=', True),
            ('document_type_id', '=', document_type_id),
            ('company_id', '=', company_id)]""",
        required=True,
        readonly=True,
        states={"draft": [("readonly", False)]},
    )

    number_start = fields.Integer(
        string="Initial Number",
        required=True,
        readonly=True,
        states={"draft": [("readonly", False)]},
    )

    number_end = fields.Integer(
        string="End Number",
        required=True,
        readonly=True,
        states={"draft": [("readonly", False)]},
    )

    justification = fields.Char(
        required=True,
        readonly=True,
        states={"draft": [("readonly", False)]},
    )

    state = fields.Selection(
        selection=[
            ("draft", _("Draft")),
            ("done", _("Done")),
        ],
        string="Status",
        readonly=True,
        default="draft",
    )

    @api.constrains("number_start", "number_end")
    def _check_range(self):
        for record in self:
            if record.company_id:
                domain = [
                    ("id", "!=", record.id),
                    ("state", "=", "done"),
                    ("document_serie_id", "=", record.document_serie_id.id),
                    "|",
                    ("number_end", ">=", record.number_end),
                    ("number_end", "=", False),
                    "|",
                    ("number_start", "<=", record.number_start),
                    ("number_start", "=", False),
                ]

                if self.search_count(domain):
                    raise ValidationError(_("Number range overlap is not allowed."))
        return True

    @api.depends("document_type_id", "document_serie_id", "number_start", "number_end")
    def _compute_name(self):
        for record in self:
            record.name = (
                f"{record.document_type_id.type}/"
                f"({record.document_serie_id.name}): "
                f"{record.number_start} - {record.number_end}"
            )

    def unlink(self):
        if self.filtered(lambda n: not n.state == "draft"):
            raise UserError(_("You can delete only draft Invalidate Number Range !"))
        return super().unlink()

    def _get_existing_documents(self):
        """Company documents already using a number of the range.

        The numbers are not expanded from the range, so a very wide range
        (e.g. 1 - 999999999) costs the same as a short one: the candidates
        of the company, type and series are read and filtered by value.
        """
        self.ensure_one()
        Document = self.env["l10n_br_fiscal.document"]
        candidates = Document.search_read(
            [
                ("company_id", "=", self.company_id.id),
                ("issuer", "=", "company"),
                ("document_type_id", "=", self.document_type_id.id),
                ("document_serie", "=", self.document_serie_id.code),
                ("document_number", "!=", False),
            ],
            ["document_number"],
        )
        start, end = self.number_start, self.number_end
        ids = [
            candidate["id"]
            for candidate in candidates
            # Same equality as the document number constraint: only the
            # canonical form of the number ("1", not "001") collides.
            if re.fullmatch(r"0|[1-9][0-9]*", candidate["document_number"])
            and start <= int(candidate["document_number"]) <= end
        ]
        return Document.browse(ids)

    def _check_existing_documents(self):
        """Refuse the range before anything is sent to the tax authority.

        Creating the invalidated documents afterwards would fail on the
        document number constraint and roll back the whole transaction, while
        the numbers would stay invalidated at the tax authority.
        """
        for record in self:
            documents = record._get_existing_documents()
            if documents:
                raise UserError(
                    _(
                        "It is not possible to invalidate this range: there "
                        "are already fiscal documents using the numbers: "
                        "%(numbers)s. Adjust the range, or invalidate the "
                        "existing document from the document itself.",
                        numbers=", ".join(
                            sorted(set(documents.mapped("document_number")), key=int)
                        ),
                    )
                )

    def action_invalidate(self):
        self._check_existing_documents()
        for record in self:
            record._invalidate()

    def _create_invalidate_document(self, document_number):
        self.env["l10n_br_fiscal.document"].create(
            {
                "document_serie_id": self.document_serie_id.id,
                "document_type_id": self.document_serie_id.document_type_id.id,
                "company_id": self.company_id.id,
                "state_edoc": SITUACAO_EDOC_INUTILIZADA,
                "issuer": "company",
                "document_number": str(document_number),
                "invalidate_event_id": self.authorization_event_id.id,
            }
        )

    def _update_document_status(self, document_id=None):
        if document_id:
            document_id.state_edoc = SITUACAO_EDOC_INUTILIZADA
            document_id.invalidate_event_id = self.authorization_event_id
        else:
            for document_number in range(self.number_start, self.number_end + 1):
                self._create_invalidate_document(document_number)

    def _invalidate(self, document_id=None):
        self.ensure_one()
        self._update_document_status(document_id)
        self.state = "done"
