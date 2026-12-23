# Copyright (C) 2009 - TODAY Renato Lima - Akretion
# Copyright 2026 - TODAY Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import logging
from datetime import datetime, time

from pytz import UTC, timezone

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import SQL

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    DOCUMENT_ISSUER_COMPANY,
    DOCUMENT_ISSUER_PARTNER,
    DOCUMENT_STATE_CANCEL,
    DOCUMENT_STATE_DRAFT,
    MODELO_FISCAL_CTE,
    MODELO_FISCAL_NFE,
)

_logger = logging.getLogger(__name__)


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

    _proxy_shadowed_columns = {
        "proxy_company_id": "company_id",
        "proxy_partner_id": "partner_id",
        "proxy_partner_shipping_id": "partner_shipping_id",
        "proxy_user_id": "user_id",
    }

    def _fill_proxy_column(self, column_name):
        shadowed = self._proxy_shadowed_columns[column_name]
        self.env.cr.execute(
            SQL(
                "UPDATE %s SET %s = %s WHERE %s IS DISTINCT FROM %s",
                SQL.identifier(self._table),
                SQL.identifier(column_name),
                SQL.identifier(shadowed),
                SQL.identifier(column_name),
                SQL.identifier(shadowed),
            )
        )
        return self.env.cr.rowcount

    def _init_column(self, column_name):
        # new proxy column on existing rows: take the shadowed column value
        if column_name in self._proxy_shadowed_columns:
            self._fill_proxy_column(column_name)
        return super()._init_column(column_name)

    @api.onchange("company_id")
    def _inverse_company_id(self):
        for doc in self:
            for move in doc.move_ids:
                if move.company_id != doc.company_id:
                    move.company_id = doc.company_id

    @api.onchange("partner_id")
    def _inverse_partner_id(self):
        for doc in self:
            for move in doc.move_ids:
                if move.partner_id != doc.partner_id:
                    move.partner_id = doc.partner_id

    @api.onchange("partner_shipping_id")
    def _inverse_partner_shipping_id(self):
        for doc in self:
            for move in doc.move_ids:
                if move.partner_shipping_id != doc.partner_shipping_id:
                    move.partner_shipping_id = doc.partner_shipping_id

    @api.onchange("user_id")
    def _inverse_user_id(self):
        for doc in self:
            for move in doc.move_ids:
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
            if record.move_ids and record.issuer == DOCUMENT_ISSUER_PARTNER:
                move_id = record.move_ids[0]
                if move_id.invoice_date:
                    user_tz = timezone(self.env.user.tz or "UTC")
                    doc_date = datetime.combine(move_id.invoice_date, time.min)
                    record.document_date = (
                        user_tz.localize(doc_date).astimezone(UTC).replace(tzinfo=None)
                    )

    def _inverse_document_date(self):
        for record in self:
            if record.move_ids and record.issuer == DOCUMENT_ISSUER_PARTNER:
                move_id = record.move_ids[0]
                if record.document_date:
                    move_id.invoice_date = record.document_date.date()

    @api.depends("issuer", "move_ids.date")
    def _compute_date_in_out(self):
        for record in self:
            if record.move_ids and record.issuer == DOCUMENT_ISSUER_PARTNER:
                move_id = record.move_ids[0]
                if move_id.date:
                    user_tz = timezone(self.env.user.tz or "UTC")
                    doc_date = datetime.combine(move_id.date, time.min)
                    record.date_in_out = (
                        user_tz.localize(doc_date).astimezone(UTC).replace(tzinfo=None)
                    )

    def _inverse_date_in_out(self):
        for record in self:
            if record.move_ids and record.issuer == DOCUMENT_ISSUER_PARTNER:
                move_id = record.move_ids[0]
                if record.date_in_out:
                    move_id.date = record.date_in_out.date()

    @api.depends("move_ids.invoice_incoterm_id")
    def _compute_incoterm_id(self):
        for record in self:
            for move in record.move_ids:
                if move.invoice_incoterm_id:
                    record.incoterm_id = move.invoice_incoterm_id
                else:
                    record.incoterm_id = False

    def _inverse_incoterm_id(self):
        for record in self:
            if record.move_ids:
                record.move_ids.invoice_incoterm_id = record.incoterm_id

    @api.depends("move_ids")
    def _compute_move_count(self):
        for record in self:
            record.move_count = len(record.move_ids)

    def unlink(self):
        non_draft_documents = self.filtered(
            lambda d: d.state_edoc != DOCUMENT_STATE_DRAFT
        )

        if non_draft_documents:
            raise UserError(
                self.env._(
                    "You cannot delete a fiscal document which is not in draft state!"
                )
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

    def write(self, vals):
        """Note a posted bill when an imported document is cancelled.

        A local cancel goes through ``action_document_cancel`` and must not
        use the source-cancellation wording. Writing the same state again
        does not add another note.
        """
        becoming_cancelled = self.browse()
        if vals.get("state_edoc") == DOCUMENT_STATE_CANCEL and not self.env.context.get(
            "l10n_br_account_skip_source_cancel_note"
        ):
            becoming_cancelled = self.filtered(
                lambda document: (
                    document.state_edoc != DOCUMENT_STATE_CANCEL
                    and document.imported_document
                    and document.issuer == DOCUMENT_ISSUER_PARTNER
                )
            )
        result = super().write(vals)
        if becoming_cancelled:
            becoming_cancelled._note_posted_bills_cancelled_at_source()
        return result

    def action_document_cancel(self):
        return super(
            FiscalDocument,
            self.with_context(l10n_br_account_skip_source_cancel_note=True),
        ).action_document_cancel()

    def _note_posted_bills_cancelled_at_source(self):
        for document in self:
            posted_moves = document.move_ids.filtered(
                lambda move: move.state == "posted"
            )
            body = document._source_cancel_message()
            for move in posted_moves:
                move.message_post(body=body, subtype_xmlid="mail.mt_note")
                document._schedule_source_cancel_alert(move)

    def _source_cancel_message(self):
        return _(
            "The fiscal document was cancelled at the source. "
            "Check this bill and decide how to handle it."
        )

    def _source_cancel_alert_user(self, move):
        """User who should treat the cancelled posted bill."""
        salesperson = move.invoice_user_id.filtered(
            lambda user: user.active and not user.share
        )
        if salesperson:
            return salesperson[:1]
        creator = move.create_uid.filtered(
            lambda user: (
                user.active
                and not user.share
                and user != self.env.ref("base.user_root")
            )
        )
        if creator:
            return creator[:1]
        return self.env.user

    def _schedule_source_cancel_alert(self, move):
        """Leave a pending activity on a posted vendor bill.

        A draft bill and a second cancellation do not create another one.
        """
        self.ensure_one()
        if move.move_type not in ("in_invoice", "in_refund"):
            return
        activity_type = self.env.ref(
            "l10n_br_account.mail_activity_fiscal_document_cancelled_at_source"
        )
        if move.activity_ids.filtered(
            lambda activity: activity.activity_type_id == activity_type
        ):
            return
        user = self._source_cancel_alert_user(move)
        move.activity_schedule(
            "l10n_br_account.mail_activity_fiscal_document_cancelled_at_source",
            summary=_("Fiscal document cancelled at the source"),
            note=self._source_cancel_message(),
            user_id=user.id,
        )

    @api.returns("mail.message", lambda value: value.id)
    def message_post(self, **kwargs):
        """
        broadcast message_post to all related account.move so
        messages in a fiscal document chatter are visible in the
        related account moves.
        """
        res = super().message_post(**kwargs)
        for doc in self:
            for move in doc.move_ids:
                move.message_post(**kwargs)
        return res

    def cancel_move_ids(self):
        for record in self:
            if record.move_ids:
                self.move_ids.button_cancel()

    def _document_cancel(self, justificative):
        result = super()._document_cancel(justificative)
        msg = f"Cancelamento: {justificative}"
        self.cancel_move_ids()
        self.message_post(body=msg)
        return result

    def _document_correction(self, justificative):
        result = super()._document_correction(justificative)
        msg = self.env._("Correction letter requested: %s", justificative)
        self.message_post(body=msg)
        return result

    def _document_deny(self):
        msg = self.env._(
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
        if not self._context.get("skip_post"):
            move_ids = self.move_ids.filtered(lambda move: move.state == "draft")
            move_ids._post()
        return result

    def action_document_back2draft(self):
        result = super().action_document_back2draft()
        # Only call button_draft if we're not already in the button_draft flow.
        # This prevents double-calling super().button_draft() while still
        # ensuring button_draft gets called when action_document_back2draft
        # is invoked directly (e.g., from tests or UI).
        if not self.env.context.get("in_button_draft"):
            for move in self.move_ids:
                if move.state != "draft":
                    move.button_draft()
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
            action["domain"] = f"[('id', 'in', {self.move_ids.ids})]"
        else:
            form_view = self.env.ref(form_view_name)
            action["views"] = [(form_view.id, "form")]
            action["res_id"] = self.move_ids.id

        return action

    def exec_after_SITUACAO_EDOC_DENEGADA(self, old_state, new_state):
        self.ensure_one()
        models_cancel_on_deny = [MODELO_FISCAL_NFE, MODELO_FISCAL_CTE]
        if (
            self.document_type_id.code in models_cancel_on_deny
            and self.issuer == DOCUMENT_ISSUER_COMPANY
        ):
            self._document_deny()
        return super().exec_after_SITUACAO_EDOC_DENEGADA(old_state, new_state)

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
