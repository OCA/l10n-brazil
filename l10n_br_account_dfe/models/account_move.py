# Copyright 2026 Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import re

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError


def normalize_doc_number(value):
    """Drop leading zeros so 001 and 1 identify the same fiscal number."""
    text = (value or "").strip()
    if not text:
        return ""
    return text.lstrip("0") or "0"


class AccountMove(models.Model):
    _inherit = "account.move"

    dfe_candidate_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal_dfe.document",
        compute="_compute_dfe_candidates",
        string="DF-e Documents",
    )
    dfe_preselected_id = fields.Many2one(
        comodel_name="l10n_br_fiscal_dfe.document",
        compute="_compute_dfe_candidates",
        string="Preselected DF-e",
    )
    dfe_candidate_count = fields.Integer(
        compute="_compute_dfe_candidates",
        string="DF-e Count",
    )
    dfe_eligible_count = fields.Integer(
        compute="_compute_dfe_candidates",
        string="Eligible DF-e Count",
    )
    dfe_preselected_type = fields.Char(
        compute="_compute_dfe_candidates",
        string="DF-e Type",
    )
    dfe_preselected_serie = fields.Char(
        compute="_compute_dfe_candidates",
        string="DF-e Series",
    )
    dfe_preselected_number = fields.Char(
        compute="_compute_dfe_candidates",
        string="DF-e Number",
    )
    dfe_preselected_date = fields.Datetime(
        compute="_compute_dfe_candidates",
        string="DF-e Date",
    )
    dfe_preselected_currency_id = fields.Many2one(
        comodel_name="res.currency",
        compute="_compute_dfe_candidates",
    )
    dfe_preselected_amount = fields.Monetary(
        compute="_compute_dfe_candidates",
        string="DF-e Amount",
        currency_field="dfe_preselected_currency_id",
    )

    def _dfe_banner_visible(self):
        self.ensure_one()
        return (
            self.move_type == "in_invoice"
            and self.state == "draft"
            and self.partner_id
            and not self.imported_document
        )

    @api.depends(
        "partner_id",
        "company_id",
        "state",
        "move_type",
        "imported_document",
        "document_number",
        "document_serie",
    )
    def _compute_dfe_candidates(self):
        for move in self:
            move._clear_dfe_candidates()
            if not move._dfe_banner_visible():
                continue
            documents = move._supplier_dfe_documents()
            contextual = documents.with_context(
                dfe_account_move_id=move.id,
                dfe_preselected_id=False,
            )
            contextual.mapped("dfe_move_block_reason")
            eligible = contextual.filtered(
                lambda document: not document.dfe_move_block_reason
            )
            preselected = move._preselected_dfe_document(eligible)
            contextual = documents.with_context(
                dfe_account_move_id=move.id,
                dfe_preselected_id=preselected.id,
            )
            contextual.mapped("dfe_move_block_reason")
            move.dfe_candidate_ids = documents
            move.dfe_candidate_count = len(documents)
            move.dfe_eligible_count = len(eligible)
            move.dfe_preselected_id = preselected
            move.dfe_preselected_currency_id = move.currency_id
            if not preselected:
                continue
            labels = dict(
                preselected._fields["fiscal_type"]._description_selection(move.env)
            )
            move.dfe_preselected_type = labels.get(preselected.fiscal_type)
            move.dfe_preselected_serie = preselected.serie
            move.dfe_preselected_number = preselected.document_number
            move.dfe_preselected_date = preselected.document_emission_date
            move.dfe_preselected_amount = preselected.document_amount
            move.dfe_preselected_currency_id = (
                preselected.currency_id or move.currency_id
            )

    def _clear_dfe_candidates(self):
        self.dfe_candidate_ids = False
        self.dfe_preselected_id = False
        self.dfe_candidate_count = 0
        self.dfe_eligible_count = 0
        self.dfe_preselected_type = False
        self.dfe_preselected_serie = False
        self.dfe_preselected_number = False
        self.dfe_preselected_date = False
        self.dfe_preselected_amount = 0.0
        self.dfe_preselected_currency_id = self.currency_id

    def _preselected_dfe_document(self, eligible):
        """Prefer the note whose number and series are already on the bill."""
        self.ensure_one()
        matched = eligible.filtered(self._dfe_matches_bill_identity)
        if len(matched) == 1:
            return matched
        if len(eligible) == 1:
            return eligible
        return self.env["l10n_br_fiscal_dfe.document"]

    def _dfe_matches_bill_identity(self, document):
        self.ensure_one()
        number = normalize_doc_number(self.document_number)
        if not number:
            return False
        if normalize_doc_number(document.document_number) != number:
            return False
        bill_serie = normalize_doc_number(self.document_serie)
        document_serie = normalize_doc_number(document.serie)
        if bill_serie and document_serie and bill_serie != document_serie:
            return False
        return True

    def _supplier_digits(self):
        self.ensure_one()
        partner = self.partner_id.commercial_partner_id or self.partner_id
        if not partner:
            return ""
        if "cnpj_cpf_stripped" in partner._fields and partner.cnpj_cpf_stripped:
            return partner.cnpj_cpf_stripped
        return re.sub(r"\D", "", partner.vat or "")

    def _supplier_dfe_documents(self):
        """Inbox documents of this bill's supplier and company.

        The consultation does not create the bill and does not change the
        inbox status. A user who cannot read the inbox sees no candidate.
        """
        self.ensure_one()
        documents = self.env["l10n_br_fiscal_dfe.document"]
        if not self.partner_id:
            return documents
        if not documents.has_access("read"):
            return documents
        partner = self.partner_id.commercial_partner_id or self.partner_id
        partners = partner | self.partner_id
        try:
            documents = documents.search(
                [
                    ("company_id", "=", self.company_id.id),
                    ("partner_id", "in", partners.ids),
                ]
            )
            digits = self._supplier_digits()
            if not digits:
                return documents
            unmatched = self.env["l10n_br_fiscal_dfe.document"].search(
                [
                    ("company_id", "=", self.company_id.id),
                    ("partner_id", "=", False),
                    ("vat", "!=", False),
                ]
            )
        except AccessError:
            return self.env["l10n_br_fiscal_dfe.document"]
        return documents | unmatched.filtered(
            lambda document, digits=digits: re.sub(r"\D", "", document.vat or "")
            == digits
        )

    def action_import_preselected_dfe_document(self):
        """Import the only eligible inbox document onto this draft bill."""
        self.ensure_one()
        if not self.dfe_preselected_id:
            raise UserError(_("Choose a DF-e document to import this vendor bill."))
        return self.action_import_dfe_document(self.dfe_preselected_id)

    def action_pdf_preselected_dfe_document(self):
        """Open the PDF of the preselected inbox document of this bill."""
        self.ensure_one()
        if not self.dfe_preselected_id:
            raise UserError(_("Choose a DF-e document to open the PDF."))
        return self._preview_dfe_pdf(self.dfe_preselected_id)

    def _preview_dfe_pdf(self, document):
        """Open the DANFE or DANFSE in a new tab instead of downloading it."""
        self.ensure_one()
        document.ensure_one()
        action = document.make_pdf()
        if not isinstance(action, dict) or action.get("type") != "ir.actions.act_url":
            return action
        url = action.get("url") or ""
        action = dict(action)
        action["url"] = url.replace("download=true", "download=false")
        action["target"] = "new"
        return action

    def action_view_dfe_candidates(self):
        """Open the supplier documents. Opening the list changes nothing."""
        self.ensure_one()
        return {
            "type": "ir.actions.act_window",
            "name": _("DF-e"),
            "res_model": "l10n_br_fiscal_dfe.document",
            "view_mode": "list",
            "views": [
                (
                    self.env.ref(
                        "l10n_br_account_dfe."
                        "l10n_br_fiscal_dfe_document_move_candidate_list"
                    ).id,
                    "list",
                )
            ],
            "domain": [("id", "in", self.dfe_candidate_ids.ids)],
            "target": "new",
            "context": {
                "dfe_account_move_id": self.id,
                "dfe_preselected_id": self.dfe_preselected_id.id,
                "create": False,
                "edit": False,
                "delete": False,
                "dialog_size": "extra-large",
            },
        }

    def action_import_dfe_document(self, document):
        """Complete this draft vendor bill with the inbox XML.

        The bill already on screen is the target. The import does not
        create a second bill. Completing the draft uses the same path as
        the inbox wizard.
        """
        self.ensure_one()
        document.ensure_one()
        if self.move_type != "in_invoice" or self.state != "draft":
            raise UserError(_("Only a draft vendor bill can receive the DF-e."))
        if self.imported_document:
            raise UserError(_("This vendor bill already has the imported XML."))
        reason = document._get_dfe_move_block_reason(self)
        if reason:
            raise UserError(reason)
        wizard = self._dfe_import_wizard(document)
        return wizard.action_import_and_open_move()

    def _dfe_can_complete_existing_bill(self):
        wizard = self.env["l10n_br_fiscal.document.import.wizard"]
        return "target_move_id" in wizard._fields and hasattr(
            wizard, "_import_onto_existing_move"
        )

    def _dfe_import_wizard(self, document):
        """Build the inbox import wizard aimed at this draft bill."""
        self.ensure_one()
        if not self._dfe_can_complete_existing_bill():
            raise UserError(
                _(
                    "Completing this vendor bill from the DF-e requires "
                    "the existing bill import."
                )
            )
        complete = document._get_complete_dfe()
        if not complete or not complete.attachment_id:
            raise UserError(
                _("You can only import a vendor bill when the DF-e is completed.")
            )
        # The bill form sets create_from_account so the fiscal document
        # waits for the accounting lines. That flag must not reach the
        # XML import, or the official document is created with no lines.
        wizard = (
            self.env["l10n_br_fiscal.document.import.wizard"]
            .with_company(self.company_id)
            .with_context(create_from_account=False, allow_fiscal_access=False)
            .create(
                {
                    "company_id": self.company_id.id,
                    "document_key": document.access_key,
                    "file": complete.attachment_id.with_context(bin_size=False).datas,
                    "target_move_id": self.id,
                }
            )
        )
        wizard._fill_wizard_from_binding()
        wizard.target_move_id = self
        wizard.create_new_move = False
        if not self.document_type_id and wizard.document_type_id:
            self.document_type_id = wizard.document_type_id
        return wizard
