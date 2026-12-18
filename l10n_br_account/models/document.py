# Copyright (C) 2009 - TODAY Renato Lima - Akretion
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from datetime import datetime, time

from pytz import UTC, timezone

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    DOCUMENT_ISSUER_COMPANY,
    DOCUMENT_ISSUER_PARTNER,
    DOCUMENT_STATE_DRAFT,
    MODELO_FISCAL_CTE,
    MODELO_FISCAL_NFE,
)


class FiscalDocument(models.Model):
    _inherit = "l10n_br_fiscal.document"

    move_ids = fields.One2many(
        comodel_name="account.move",
        inverse_name="fiscal_document_id",
        string="Invoices",
    )

    move_count = fields.Integer(
        string="Invoice count",
        compute="_compute_move_count",
        readonly=True,
    )

    # -------------------------------------------------------------------------
    # PROXY FIELDS FOR _inherits SHADOWED NAMES
    # -------------------------------------------------------------------------
    # When using _inherits (delegation), fields with identical names on both
    # the child and delegated model may not synchronize correctly. To avoid
    # ORM sync issues, we define proxy_* fields as plain stored fields. Then
    # the actual fields point to the proxies via related, ensuring
    # consistency and editability. Same pattern used in document_line.py.

    proxy_company_id = fields.Many2one(
        comodel_name="res.company",
        string="Company (proxy)",
        help="Technical Field.",
        default=lambda self: self.env.company,
    )
    proxy_partner_id = fields.Many2one(
        comodel_name="res.partner",
        string="Partner (proxy)",
        help="Technical Field.",
    )
    proxy_partner_shipping_id = fields.Many2one(
        comodel_name="res.partner",
        string="Shipping Partner (proxy)",
        help="Technical Field.",
    )

    # -------------------------------------------------------------------------
    # SHADOWED FIELDS SYNC
    # -------------------------------------------------------------------------

    company_id = fields.Many2one(
        related="proxy_company_id",
        store=True,
        precompute=True,
        readonly=False,
        default=None,
    )
    partner_id = fields.Many2one(
        related="proxy_partner_id",
        store=True,
        precompute=True,
        readonly=False,
    )
    partner_shipping_id = fields.Many2one(
        related="proxy_partner_shipping_id",
        store=True,
        precompute=True,
        readonly=False,
    )

    @api.onchange("company_id")
    def _inverse_company_id(self):
        for doc in self:
            for move in doc.sudo().move_ids:
                if move.company_id != doc.company_id:
                    move.company_id = doc.company_id

    @api.onchange("partner_id")
    def _inverse_partner_id(self):
        for doc in self:
            for move in doc.sudo().move_ids:
                if move.partner_id != doc.partner_id:
                    move.partner_id = doc.partner_id

    @api.onchange("partner_shipping_id")
    def _inverse_partner_shipping_id(self):
        for doc in self:
            for move in doc.sudo().move_ids:
                if move.partner_shipping_id != doc.partner_shipping_id:
                    move.partner_shipping_id = doc.partner_shipping_id

    @api.onchange("user_id")
    def _inverse_user_id(self):
        for doc in self:
            for move in doc.sudo().move_ids:
                if move.user_id != doc.user_id:
                    move.user_id = doc.user_id

    fiscal_line_ids = fields.One2many(
        copy=False,
    )

    # For some reason, perhaps limitation of _inhertis,
    # the related directly in the account.move does not work correctly.
    incoterm_id = fields.Many2one(
        comodel_name="account.incoterms",
        string="Fiscal Inconterm",
        compute="_compute_incoterm_id",
        inverse="_inverse_incoterm_id",
    )

    document_date = fields.Datetime(
        compute="_compute_document_date", inverse="_inverse_document_date", store=True
    )

    date_in_out = fields.Datetime(
        compute="_compute_date_in_out", inverse="_inverse_date_in_out", store=True
    )

    proxy_user_id = fields.Many2one(
        comodel_name="res.users",
        string="User (proxy)",
        help="Technical Field.",
    )

    user_id = fields.Many2one(
        related="proxy_user_id",
        store=True,
        precompute=True,
        readonly=False,
        default=None,
    )

    @api.depends("issuer", "move_ids.invoice_date")
    def _compute_document_date(self):
        for record in self:
            moves = record.sudo().move_ids
            if (
                record.issuer == DOCUMENT_ISSUER_PARTNER
                and not record.imported_document
                and moves
            ):
                move_id = moves[0]
                if move_id.invoice_date:
                    user_tz = timezone(self.env.user.tz or "UTC")
                    doc_date = datetime.combine(move_id.invoice_date, time.min)
                    record.document_date = (
                        user_tz.localize(doc_date).astimezone(UTC).replace(tzinfo=None)
                    )

    def _inverse_document_date(self):
        for record in self:
            move = record.sudo().move_ids[:1]
            if record.issuer != DOCUMENT_ISSUER_PARTNER or not record.document_date:
                continue
            invoice_date = record.document_date.date()
            if move and move.invoice_date != invoice_date:
                # the invoice is changed with the rights of the user
                move.with_env(self.env).invoice_date = invoice_date

    @api.depends("issuer", "move_ids.date")
    def _compute_date_in_out(self):
        for record in self:
            moves = record.sudo().move_ids
            if (
                record.issuer == DOCUMENT_ISSUER_PARTNER
                and not record.imported_document
                and moves
            ):
                move_id = moves[0]
                if move_id.date:
                    user_tz = timezone(self.env.user.tz or "UTC")
                    doc_date = datetime.combine(move_id.date, time.min)
                    record.date_in_out = (
                        user_tz.localize(doc_date).astimezone(UTC).replace(tzinfo=None)
                    )

    def _inverse_date_in_out(self):
        for record in self:
            move = record.sudo().move_ids[:1]
            if record.issuer != DOCUMENT_ISSUER_PARTNER or not record.date_in_out:
                continue
            date = record.date_in_out.date()
            if move and move.date != date:
                # the invoice is changed with the rights of the user
                move.with_env(self.env).date = date

    @api.depends("move_ids.invoice_incoterm_id")
    def _compute_incoterm_id(self):
        for record in self:
            for move in record.sudo().move_ids:
                if move.invoice_incoterm_id:
                    record.incoterm_id = move.invoice_incoterm_id
                else:
                    record.incoterm_id = False

    def _inverse_incoterm_id(self):
        for record in self:
            for move in record.sudo().move_ids:
                if move.invoice_incoterm_id != record.incoterm_id:
                    # the invoice is changed with the rights of the user
                    move.with_env(self.env).invoice_incoterm_id = record.incoterm_id

    @api.depends("move_ids")
    def _compute_move_count(self):
        for record in self:
            record.move_count = len(record.sudo().move_ids)

    def unlink(self):
        non_draft_documents = self.filtered(
            lambda d: d.state_edoc != DOCUMENT_STATE_DRAFT
        )

        if non_draft_documents:
            UserError(
                _("You cannot delete a fiscal document which is not in draft state!")
            )
        return super().unlink()

    @api.model
    def _sync_shadow_fields(self, vals):
        if "partner_id" not in vals and "proxy_partner_id" in vals:
            vals["partner_id"] = vals["proxy_partner_id"]
        if "partner_shipping_id" not in vals and "proxy_partner_shipping_id" in vals:
            vals["partner_shipping_id"] = vals["proxy_partner_shipping_id"]
        if "company_id" not in vals and "proxy_company_id" in vals:
            vals["company_id"] = vals["proxy_company_id"]
        if "user_id" not in vals and "proxy_user_id" in vals:
            vals["user_id"] = vals["proxy_user_id"]

    @api.model_create_multi
    def create(self, vals_list):
        """
        It's not allowed to create a fiscal document line without a document_type_id
        anyway. But instead of letting Odoo crash in this case we simply avoid creating
        the record. This makes it possible to create an account.move without a
        fiscal_document_id despite the _inherits system:
        Odoo will write NULL as the value in this case.
        """
        for vals in vals_list:
            self._sync_shadow_fields(vals)

        if self._context.get("create_from_account"):
            filtered_vals_list = []
            for values in vals_list:
                if values.get("document_type_id") or values.get("document_serie_id"):
                    # we also disable the fiscal_line_ids creation here to
                    # let the ORM create them later from the account.move.line records
                    values.update({"fiscal_line_ids": False})
                    filtered_vals_list.append(values)
            return super().create(filtered_vals_list)
        else:
            return super().create(vals_list)

    def _update_cache(self, values, validate=True):
        """
        Overriden to avoid raising error with ensure_one() in super()
        when called from some account.move onchange
        as we allow empty fiscal document in account.move.
        """
        if len(self) == 0:
            return
        return super()._update_cache(values, validate)

    @api.returns("mail.message", lambda value: value.id)
    def message_post(self, **kwargs):
        """
        broadcast message_post to all related account.move so
        messages in a fiscal document chatter are visible in the
        related account moves.
        """
        res = super().message_post(**kwargs)
        # who cannot write on the invoices keeps the message on the document
        if not self.env["account.move"].check_access_rights(
            "write", raise_exception=False
        ):
            return res
        for doc in self:
            for move in doc.move_ids:
                move.message_post(**kwargs)
        return res

    def _check_cancel_move_ids_allowed(self):
        """Fail fast on closed period before the irreversible SEFAZ call."""
        for record in self:
            # a check, which holds whatever the rights of who asks
            moves = record.sudo().move_ids.filtered(lambda m: m.state == "posted")
            if moves:
                moves._check_fiscalyear_lock_date()
                moves.line_ids._check_tax_lock_date()

    def cancel_move_ids(self):
        # Replicate the core button_draft cleanup (analytic + reconcile)
        # without invoking the override that blocks documents already
        # cancelled at SEFAZ.
        for record in self:
            if not record.sudo().move_ids:
                continue
            moves = record.move_ids
            moves.mapped("line_ids.analytic_line_ids").unlink()
            moves.mapped("line_ids").remove_move_reconcile()
            moves.button_cancel()

    def _document_cancel(self, justificative):
        self._check_cancel_move_ids_allowed()
        result = super()._document_cancel(justificative)
        msg = f"Cancelamento: {justificative}"
        self.cancel_move_ids()
        self.message_post(body=msg)
        return result

    def _document_correction(self, justificative):
        result = super()._document_correction(justificative)
        msg = _("Correction letter requested: %s") % justificative
        self.message_post(body=msg)
        return result

    def _document_deny(self):
        msg = _(
            "Canceled due to the denial of document %(document_number)s",
            document_number=self.document_number,
        )
        self.cancel_move_ids()
        self.message_post(body=msg)

    def _after_document_deny(self):
        """Cancel linked account moves when NFe/CTe is denied."""
        models_cancel_on_deny = [MODELO_FISCAL_NFE, MODELO_FISCAL_CTE]
        if (
            self.document_type_id.code in models_cancel_on_deny
            and self.issuer == DOCUMENT_ISSUER_COMPANY
        ):
            self._document_deny()

    def action_document_confirm(self):
        result = super().action_document_confirm()
        # who has no right on the invoices confirms the document and leaves the
        # posting of its invoice to who has
        if not self._context.get("skip_post") and self.env[
            "account.move"
        ].check_access_rights("read", raise_exception=False):
            move_ids = self.move_ids.filtered(lambda move: move.state == "draft")
            if move_ids:
                move_ids._post()
        return result

    def action_document_back2draft(self):
        result = super().action_document_back2draft()
        if self.sudo().move_ids:
            self.move_ids.button_draft()
        return result

    def action_view_invoice(self):
        self.ensure_one()
        form_view_name = "account.view_move_form"

        if not self.move_ids or not self.move_ids[0].move_type:
            return
        move_type = self.move_ids[0].move_type
        xmlid = f"account.action_move_{move_type}_type"
        action = self.env["ir.actions.act_window"]._for_xml_id(xmlid)

        if len(self.move_ids) > 1:
            action["domain"] = "[('id', 'in', %s)]" % self.move_ids.ids
        else:
            form_view = self.env.ref(form_view_name)
            action["views"] = [(form_view.id, "form")]
            action["res_id"] = self.move_ids.id

        return action

    def _vendor_bill_import_block_reason(self):
        """Stop a second vendor bill for a document already in use.

        A posted bill and a draft bill are different reasons. A cancelled
        bill no longer holds the document.
        """
        self.ensure_one()
        # Only decides a state shown on the inbox, which a fiscal user reads
        # without access to bills: the sudo read stays here and only the
        # message text leaves. Opening the bill still asks for its access.
        moves = self.sudo().move_ids.filtered(
            lambda move: move.move_type in ("in_invoice", "in_refund")
            and move.state != "cancel"
        )
        posted = moves.filtered(lambda move: move.state == "posted")
        if posted:
            return _(
                "This document is already posted on %(invoice)s.",
                invoice=posted[:1].display_name,
            )
        if moves:
            return _(
                "This document is already linked to %(invoice)s.",
                invoice=moves[:1].display_name,
            )
        return False

    def _check_document_import(self):
        """Ensure an imported fiscal document has the minimum data required
        to generate a valid account move (and a sound SPED basis).

        Raises a single UserError listing every problem found so the user
        can fix the de-para in one pass instead of one error at a time.
        """
        self.ensure_one()
        errors = []
        for line in self.fiscal_line_ids:
            label = line.name or line.product_id.display_name or _("Unknown")
            if not line.product_id:
                errors.append(_("- %s: no product matched.") % label)
            if not line.uom_id:
                errors.append(_("- %s: no unit of measure.") % label)
            if not line.quantity:
                errors.append(_("- %s: no quantity.") % label)
            if not line.price_unit and line.fiscal_amount_total:
                # A zero unit price with a zero line total is a legitimate
                # free line (bonificação / amostra grátis declared with
                # vUnCom=0). Only flag the inconsistent case where amounts
                # exist but the unit price was not resolved.
                errors.append(_("- %s: no unit price.") % label)
        if errors:
            raise UserError(
                _("The document cannot be imported due to incomplete lines:\n%s")
                % "\n".join(errors)
            )

    def dfe_utilization_from_bills(self):
        """Inbox utilization while a vendor bill for this document is posted.

        ``l10n_br_fiscal_dfe`` calls this when accounting is installed. A
        draft or cancelled bill does not count, so cancelling the bill
        returns an authorized inbox row to available.
        """
        self.ensure_one()
        # Read-only decision of a computed field shown to users without
        # access to bills; nothing with sudo is returned.
        posted = self.sudo().move_ids.filtered(
            lambda move: (
                move.company_id == self.company_id
                and move.move_type in ("in_invoice", "in_refund")
                and move.state == "posted"
            )
        )
        return "posted" if posted else False
