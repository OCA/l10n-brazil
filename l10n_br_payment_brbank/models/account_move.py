# Copyright 2026 KMEE
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

import base64

from odoo import _, fields, models
from odoo.exceptions import UserError
from odoo.tools.pdf import merge_pdf

from .payment_provider import BRBANK


class AccountMove(models.Model):
    _inherit = "account.move"

    brbank_boleto_printable = fields.Boolean(compute="_compute_brbank_boleto_printable")
    brbank_hide_capture = fields.Boolean(
        compute="_compute_brbank_hide_capture",
        help="Every authorized transaction is a brbank title: the core Capture and "
        "Void buttons give way to Check at the bank and Write off at the bank.",
    )

    def _compute_brbank_hide_capture(self):
        for move in self:
            txs = move.authorized_transaction_ids
            move.brbank_hide_capture = bool(txs) and all(
                tx.provider_code == BRBANK for tx in txs
            )

    def _brbank_printable_transactions(self):
        """Live boletos of the invoice (Pix-only charges have no boleto)."""
        self.ensure_one()
        return self._boleto_report_transactions().filtered(
            lambda t: t.provider_code == BRBANK and (t.barcode or t.digitable_line)
        )

    def _compute_brbank_boleto_printable(self):
        for move in self:
            move.brbank_boleto_printable = bool(
                move.move_type == "out_invoice"
                and move.state == "posted"
                and move._brbank_printable_transactions()
            )

    def action_brbank_print_boletos(self):
        """One PDF with every live boleto of the invoice, attached to it."""
        self.ensure_one()
        pdfs = [
            base64.b64decode(tx.boleto_pdf)
            for tx in self._brbank_printable_transactions()
            if tx.boleto_pdf or tx._brbank_fetch_pdf(raise_reason=True)
        ]
        if not pdfs:
            raise UserError(_("No boleto of this invoice can be printed yet."))
        content = pdfs[0] if len(pdfs) == 1 else merge_pdf(pdfs)
        name = _("Boleto %s.pdf", self.name.replace("/", "-"))
        Attachment = self.env["ir.attachment"]
        attachment = Attachment.search(
            [
                ("res_model", "=", self._name),
                ("res_id", "=", self.id),
                ("name", "=", name),
            ],
            limit=1,
        )
        values = {"datas": base64.b64encode(content), "mimetype": "application/pdf"}
        if attachment:
            attachment.write(values)
        else:
            attachment = Attachment.create(
                dict(values, name=name, res_model=self._name, res_id=self.id)
            )
        return {
            "type": "ir.actions.act_url",
            "url": f"/web/content/{attachment.id}?download=true",
            "target": "new",
        }

    def _compute_invoice_date_due(self):
        """Core reads the payment term: an extended boleto would go back on the
        next reconciliation."""
        res = super()._compute_invoice_date_due()
        for move in self.filtered(lambda m: m.state == "posted" and m.transaction_ids):
            dates = move.due_line_ids.filtered("date_maturity").mapped("date_maturity")
            if dates:
                move.invoice_date_due = max(dates)
        return res

    def button_draft(self):
        """A draft or canceled invoice charges nothing: its boletos leave the bank.
        Core's `button_cancel` of a posted invoice passes here too."""
        transactions = (
            self.sudo()
            .mapped("transaction_ids")
            .filtered(
                lambda t: t.provider_code == BRBANK
                and t.state in ("draft", "pending", "authorized")
            )
        )
        res = super().button_draft()
        transactions._brbank_queue_write_off(_("Invoice reset to draft or canceled."))
        return res

    def _boleto_get_active_transactions(self, moveline):
        """A boleto with its write-off queued no longer charges the installment:
        posting again issues a new one."""
        return (
            super()
            ._boleto_get_active_transactions(moveline)
            .filtered(
                lambda t: t.provider_code != BRBANK or not t._brbank_pending_write_off()
            )
        )

    def _brbank_without_queued_write_off(self, transactions):
        return transactions.filtered(
            lambda t: t.provider_code != BRBANK
            or not t.sudo()._brbank_pending_write_off()
        )

    def _boleto_portal_transactions(self):
        """A boleto waiting for its write-off (the BB refuses it in the first 30
        minutes) is no longer offered to the customer."""
        return self._brbank_without_queued_write_off(
            super()._boleto_portal_transactions()
        )

    def _boleto_report_transactions(self):
        return self._brbank_without_queued_write_off(
            super()._boleto_report_transactions()
        )

    def _boleto_prepare_transaction_values(self, installment, index):
        """Stable keys of the bank title: the idempotency key and the seu numero
        follow the installment and the attempt."""
        values = super()._boleto_prepare_transaction_values(installment, index)
        if self.payment_mode_id.payment_provider_id.sudo().code != BRBANK:
            return values
        attempt = len(
            self.transaction_ids.filtered(
                lambda t: t.move_line_id == installment and t.provider_code == BRBANK
            )
        )
        values.update(
            {
                "brbank_idempotency_key": self.env[
                    "payment.transaction"
                ]._brbank_new_idempotency_key(f"aml{installment.id}-{attempt}"),
                "brbank_seu_numero": f"{installment.id}{attempt:02d}",
            }
        )
        return values
