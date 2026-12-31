# Copyright 2023 Akretion (Raphaẽl Valyi <raphael.valyi@akretion.com.br>)
# Copyright 2026 - TODAY Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import logging

from erpbrasil.base.misc import punctuation_rm

from odoo import _, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


def normalize_doc_number(value):
    """Drop leading zeros so 001 and 1 identify the same fiscal number."""
    text = (value or "").strip()
    if not text:
        return ""
    return text.lstrip("0") or "0"


class DocumentImportWizard(models.TransientModel):
    """
    Extend the generic Document Importer so that importing
    a fiscal document will also create an account move and so
    it can be used sequencially with several attachments from
    the vendor bills upload button.

    When a draft vendor bill already exists for the same supplier
    document, the XML completes that bill instead of creating another.
    """

    _inherit = "l10n_br_fiscal.document.import.wizard"

    # a transient wizard cannot be linked to any persistent
    # account.move record. So in case the user upload several
    # attachments, the solution we implemented
    # is to store the id of the 1st imported move and redirect
    # to the next imported account.move from there.
    first_imported_move_id = fields.Integer()
    imported_move_ids = fields.Char(
        help="Vendor bills already imported or completed in this batch.",
    )

    def _check_imported_bill_allowed(self):
        """Refuse a vendor bill the inbox or an existing bill already blocks.

        Runs before the fiscal document is created, so a refused confirmation
        leaves no invoice behind.
        """
        self.ensure_one()
        if self.file and not (self.document_key or "").replace(" ", ""):
            self._onchange_file()
        key = (self.document_key or "").replace(" ", "")
        if not key:
            return
        inbox_model = self.env.get("l10n_br_fiscal_dfe.document")
        if inbox_model is not None:
            inbox = inbox_model.search(
                [
                    ("access_key", "=", key),
                    ("company_id", "=", self.company_id.id),
                ],
                limit=1,
            )
            if inbox:
                inbox._check_import_allowed()
        document = self.env["l10n_br_fiscal.document"].search(
            [
                ("document_key", "=", key),
                ("company_id", "=", self.company_id.id),
            ],
            limit=1,
        )
        if not document:
            return
        reason = document._vendor_bill_import_block_reason()
        if reason:
            raise UserError(reason)

    candidate_move_ids = fields.Many2many(
        comodel_name="account.move",
        string="Candidate Vendor Bills",
    )
    target_move_id = fields.Many2one(
        comodel_name="account.move",
        string="Vendor Bill to Complete",
        domain="[('id', 'in', candidate_move_ids)]",
    )
    create_new_move = fields.Boolean(
        string="Create a new vendor bill",
    )
    confirm_divergence = fields.Boolean(
        string="Confirm quantity and amount differences",
    )

    def _find_existing_document(self):
        """Reuse only an official imported document of this company."""
        key = (self.document_key or "").replace(" ", "")
        document = self.env["l10n_br_fiscal.document"]
        if key and self.company_id:
            document = document.search(
                [
                    ("document_key", "=", key),
                    ("company_id", "=", self.company_id.id),
                    ("imported_document", "=", True),
                ],
                limit=1,
            )
        self.document_id = document

    def _fill_wizard_from_binding(self):
        binding = super()._fill_wizard_from_binding()
        self._prepare_import_candidates()
        return binding

    def _issuer_partner_ids(self):
        partner = self.issuer_partner_id or self.partner_id
        if not partner:
            return []
        digits = punctuation_rm(partner.vat or "")
        partners = partner.commercial_partner_id
        if digits:
            partners |= self.env["res.partner"].search(
                [("cnpj_cpf_stripped", "=", digits)]
            )
        # A delivery or invoice contact may have no VAT of its own. Keep it
        # eligible even when the issuer search found the commercial partner.
        commercials = partners.commercial_partner_id
        return (partners | commercials | commercials.child_ids).ids

    def _search_candidate_moves(self):
        """Draft vendor bills that may receive this XML."""
        moves = self.env["account.move"]
        if not self.company_id:
            return moves
        partner_ids = self._issuer_partner_ids()
        if partner_ids:
            domain = [
                ("move_type", "=", "in_invoice"),
                ("state", "=", "draft"),
                ("company_id", "=", self.company_id.id),
                ("partner_id", "in", partner_ids),
            ]
            if self.document_type_id:
                domain.append(("document_type_id", "=", self.document_type_id.id))
            moves = moves.search(domain)
        key = (self.document_key or "").replace(" ", "")
        if key:
            keyed = self.env["l10n_br_fiscal.document"].search(
                [
                    ("document_key", "=", key),
                    ("company_id", "=", self.company_id.id),
                ]
            )
            moves |= keyed.move_ids.filtered(
                lambda move: move.state == "draft" and move.move_type == "in_invoice"
            )
        return moves.filtered(
            lambda move: (
                not move.sudo().fiscal_document_id.imported_document
                or move.fiscal_document_id.id == self.document_id.id
            )
        )

    def _search_closed_moves(self):
        """Posted or cancelled bills that already use this document identity."""
        moves = self.env["account.move"]
        if not self.company_id:
            return moves
        partner_ids = self._issuer_partner_ids()
        number = normalize_doc_number(self.document_number)
        serie = normalize_doc_number(self.document_serie)
        if partner_ids and number:
            closed = self.env["account.move"].search(
                [
                    ("move_type", "=", "in_invoice"),
                    ("state", "!=", "draft"),
                    ("company_id", "=", self.company_id.id),
                    ("partner_id", "in", partner_ids),
                ]
            )
            if self.document_type_id:
                closed = closed.filtered(
                    lambda move: move.document_type_id == self.document_type_id
                )
            for move in closed:
                same_number = normalize_doc_number(move.document_number) == number
                same_serie = normalize_doc_number(move.document_serie) == serie
                if same_number and same_serie:
                    moves |= move
        key = (self.document_key or "").replace(" ", "")
        if key:
            keyed = self.env["l10n_br_fiscal.document"].search(
                [
                    ("document_key", "=", key),
                    ("company_id", "=", self.company_id.id),
                ]
            )
            moves |= keyed.move_ids.filtered(
                lambda move: move.state != "draft" and move.move_type == "in_invoice"
            )
        return moves

    def _is_strong_move_match(self, move):
        """Number and series identify the bill."""
        number = normalize_doc_number(self.document_number)
        serie = normalize_doc_number(self.document_serie)
        if not number:
            return False
        return (
            normalize_doc_number(move.document_number) == number
            and normalize_doc_number(move.document_serie) == serie
        )

    def _prepare_import_candidates(self):
        candidates = self._search_candidate_moves()
        self.candidate_move_ids = candidates
        strong = candidates.filtered(lambda move: self._is_strong_move_match(move))
        if len(strong) == 1:
            self.target_move_id = strong
            self.create_new_move = False
        elif self.target_move_id not in candidates:
            self.target_move_id = False

    def _raise_if_closed_identity(self):
        closed = self._search_closed_moves()
        if not closed:
            return
        move = closed[:1]
        raise UserError(
            _(
                "Vendor bill %(bill)s is %(state)s for this fiscal document "
                "and cannot receive the XML.",
                bill=move.display_name,
                state=move.state,
            )
        )

    def _draft_imported_move(self):
        self._find_existing_document()
        document = self.document_id
        if not document:
            return self.env["account.move"]
        return document.move_ids.filtered(
            lambda move: move.state == "draft"
            and move.move_type == "in_invoice"
            and move._fiscal_lines_already_applied()
        )[:1]

    def _candidate_choice_required(self):
        if self.create_new_move or self.target_move_id:
            return False
        candidates = self.candidate_move_ids or self._search_candidate_moves()
        return bool(candidates)

    def _release_shell_identity(self, shell):
        """Clear key and number that would block creating the official document."""
        if not shell:
            return
        vals = {}
        key = (self.document_key or "").replace(" ", "")
        shell_key = (shell.document_key or "").replace(" ", "")
        if key and shell_key == key:
            vals["document_key"] = False
        number = normalize_doc_number(self.document_number)
        serie = normalize_doc_number(self.document_serie)
        same_number = number and normalize_doc_number(shell.document_number) == number
        same_serie = normalize_doc_number(shell.document_serie) == serie
        if same_number and same_serie:
            vals["document_number"] = False
        if vals:
            shell.write(vals)

    def _validate_target_move_for_import(self, move, document):
        """Recheck the selected bill immediately before replacing its shell.

        The form domain is only a client-side filter. The bill may also have
        changed since the preview, and confirming amount differences must not
        authorize replacing another official fiscal document.
        """
        self.ensure_one()
        move.ensure_one()
        if move not in self._search_candidate_moves():
            raise UserError(
                _(
                    "The selected vendor bill is no longer eligible for this "
                    "import. Review the candidates and try again."
                )
            )
        if (
            move.fiscal_document_id
            and move.fiscal_document_id.imported_document
            and move.fiscal_document_id != document
        ):
            raise UserError(
                _(
                    "Vendor bill %(bill)s is already linked to another imported "
                    "fiscal document and cannot be replaced.",
                    bill=move.display_name,
                )
            )
        other_bill = document.move_ids.filtered(
            lambda candidate: candidate != move
            and candidate.state != "cancel"
            and candidate.move_type in ("in_invoice", "in_refund")
        )[:1]
        if other_bill:
            raise UserError(
                _(
                    "This fiscal document is already linked to vendor bill "
                    "%(bill)s and cannot be applied to %(target)s.",
                    bill=other_bill.display_name,
                    target=move.display_name,
                )
            )

    def _import_onto_existing_move(self):
        """Create the official document and apply it to the selected draft bill.

        Eligibility is checked again inside the savepoint, before the shell's
        key or number is cleared. A failure restores that identity.
        """
        self.ensure_one()
        move = self.target_move_id
        if not move or move.state != "draft":
            raise UserError(_("Select a draft vendor bill to complete."))
        shell = move.fiscal_document_id
        self._select_company_from_destination()
        importer = self.with_company(self.company_id or move.company_id)
        with importer.env.cr.savepoint():
            importer._find_existing_document()
            importer._validate_target_move_for_import(move, importer.document_id)
            if importer.document_id:
                document = importer.document_id
            else:
                importer._release_shell_identity(shell)
                _binding, document = importer._create_edoc_from_file()
                importer.document_id = document
            importer._validate_target_move_for_import(move, document)
            if importer.date_in_out and not document.date_in_out:
                document.date_in_out = importer.date_in_out
            document._check_document_import()
            move.with_company(importer.company_id)._apply_imported_fiscal_document(
                document,
                confirm_divergence=importer.confirm_divergence,
            )
            importer._link_purchase_order_lines(move, document)
        return document

    def _link_purchase_order_lines(self, move, fiscal_document):
        """Hook for l10n_br_purchase_dfe.

        This module completes the vendor bill. Linking a purchase order
        line stays in the module that already knows xPed and the single
        service line.
        """
        return move

    def _action_open_move(self, move):
        return {
            "name": self.env._("Imported Invoice"),
            "type": "ir.actions.act_window",
            "target": "current",
            "views": [[False, "form"]],
            "res_id": move.id,
            "res_model": "account.move",
        }

    def _refuse_ineligible_source(self):
        """Block a cancelled or denied source before filling the selected bill.

        An authorized document linked to the draft being completed is the
        bill this wizard is about to fill, so that link is not a second
        import. A confirmation that does not name the bill keeps the full
        inbox and vendor-bill check.
        """
        self.ensure_one()
        key = (self.document_key or "").replace(" ", "")
        if not key:
            return
        inbox_model = self.env.get("l10n_br_fiscal_dfe.document")
        if inbox_model is None:
            return
        inbox = inbox_model.search(
            [
                ("access_key", "=", key),
                ("company_id", "=", self.company_id.id),
            ],
            limit=1,
        )
        if inbox and inbox.document_state and inbox.document_state != "1":
            inbox._check_import_allowed()

    def _guard_import_confirmation(self):
        """Apply the inbox block, then this wizard's closed-bill block.

        Completing the selected draft skips the "already linked" reason for
        that bill. Creating a new bill still refuses a document the inbox
        or another vendor bill already holds.
        """
        self.ensure_one()
        if self.target_move_id and not self.create_new_move:
            self._refuse_ineligible_source()
        else:
            self._check_imported_bill_allowed()
        self._raise_if_closed_identity()

    def action_import_and_open_document(self):
        self._guard_import_confirmation()
        existing = self._draft_imported_move()
        if existing:
            self.document_id = existing.fiscal_document_id
            return self.action_open_document()
        if self.target_move_id and not self.create_new_move:
            self._import_onto_existing_move()
            return self.action_open_document()
        self._check_imported_bill_allowed()
        return super().action_import_and_open_document()

    def action_import_and_open_move(self):
        """
        Import the current file into a new vendor bill, or complete the
        draft bill selected on the wizard.
        """
        self._guard_import_confirmation()
        existing = self._draft_imported_move()
        if existing:
            return self._finish_move_import(existing.id)

        if self.target_move_id and not self.create_new_move:
            self._import_onto_existing_move()
            return self._finish_move_import(self.target_move_id.id)

        if self._candidate_choice_required():
            raise UserError(
                _("Select the vendor bill to complete, or choose to create a new one.")
            )
        if self.create_new_move:
            self._raise_if_new_move_duplicates_shell()

        _binding, fiscal_document = self._import_edoc()
        fiscal_document._check_document_import()
        move_type = f"{self.fiscal_operation_type}_invoice"
        # the bill belongs to the company of the document it comes from: its
        # journal (and hence its company and its taxes) is resolved there, not
        # in the user's current company
        move_model = self.env["account.move"].with_company(fiscal_document.company_id)
        move_form = move_model.import_fiscal_document(
            fiscal_document,
            move_type=move_type,
        )
        move = self.env["account.move"].browse(move_form.id)
        self._link_purchase_order_lines(move, fiscal_document)
        return self._finish_move_import(move.id)

    def _raise_if_new_move_duplicates_shell(self):
        key = (self.document_key or "").replace(" ", "")
        if not key:
            return
        shell = self.env["l10n_br_fiscal.document"].search(
            [
                ("document_key", "=", key),
                ("company_id", "=", self.company_id.id),
                ("imported_document", "=", False),
            ],
            limit=1,
        )
        bill = shell.move_ids.filtered(lambda move: move.state != "cancel")[:1]
        if bill:
            raise UserError(
                _(
                    "Access key %(key)s is already on vendor bill %(bill)s. "
                    "Complete that bill instead of creating a new one.",
                    key=key,
                    bill=bill.display_name,
                )
            )

    def _finish_move_import(self, move_id):
        attachments = (
            self.env["ir.attachment"]
            .sudo()
            .search(
                [
                    ("res_model", "=", "l10n_br_fiscal.document.import.wizard"),
                    ("res_id", "=", self.id),
                    ("create_uid", "=", self._uid),
                ],
                order="id",
            )
        )
        if attachments:
            attachments[0].res_model = "account.move"
            attachments[0].res_id = move_id

        self._remember_imported_move(move_id)
        if len(attachments) > 1:
            return self._get_importer_action(attachments[1:], move_id=move_id)
        move_ids = self._imported_move_id_list()
        if len(move_ids) <= 1 and not self.first_imported_move_id:
            return self._action_open_move(self.env["account.move"].browse(move_id))
        moves = self.env["account.move"].browse(move_ids).exists()
        return {
            "name": self.env._("Imported Invoices"),
            "type": "ir.actions.act_window",
            "target": "current",
            "views": [[False, "tree"], [False, "form"]],
            "res_ids": moves.ids,
            "res_model": "account.move",
        }

    def _imported_move_id_list(self):
        """Bill ids already processed in this batch, in import order."""
        self.ensure_one()
        move_ids = []
        for value in (self.imported_move_ids or "").split(","):
            if value.isdigit():
                move_ids.append(int(value))
        return move_ids

    def _remember_imported_move(self, move_id):
        """Keep a completed draft even when another user created it."""
        self.ensure_one()
        move_ids = self._imported_move_id_list()
        if move_id not in move_ids:
            move_ids.append(move_id)
        self.imported_move_ids = ",".join(str(item) for item in move_ids)

    def _is_xml_attachment(self, attachment):
        if attachment.mimetype in ("application/xml", "text/xml"):
            return True
        return (attachment.name or "").lower().endswith(".xml")

    def _get_importer_action(self, attachments, move_id=None):
        """
        Try to parse the 1st XML of the attachments to
        detect its type and return the wizard import action.
        Also mark the other XML attachments to be imported next.
        """
        xml_attachments = attachments.filtered(self._is_xml_attachment)
        if not xml_attachments:
            raise UserError(
                self.env._(
                    "None of the uploaded files is an XML: %(names)s",
                    names=", ".join(attachments.mapped("name")),
                )
            )
        ignored_attachments = attachments - xml_attachments
        if ignored_attachments:
            _logger.info(
                "Not importing the files that are not XML: %s",
                ", ".join(ignored_attachments.mapped("name")),
            )

        wizard = self.env["l10n_br_fiscal.document.import.wizard"].create(
            {
                "file": xml_attachments[0].datas,
                "file_name": xml_attachments[0].name,
                "first_imported_move_id": self.first_imported_move_id or move_id,
                "imported_move_ids": self.imported_move_ids,
            }
        )

        for attachment in xml_attachments:
            # this link will allow to retrieve the next attachments to import:
            attachment.res_model = "l10n_br_fiscal.document.import.wizard"
            attachment.res_id = wizard.id

        wizard._onchange_file()
        return {
            "name": self.env._("Adjust Importation"),
            "type": "ir.actions.act_window",
            "target": "new",
            "views": [[False, "form"]],
            "res_id": wizard.id,
            "res_model": "l10n_br_fiscal.document.import.wizard",
        }
