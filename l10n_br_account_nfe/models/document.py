# Copyright (C) 2022-Today - Engenere (<https://engenere.one>).
# @author Antônio S. Pereira Neto <neto@engenere.one>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

from contextlib import contextmanager

from odoo import Command, _, api, fields, models
from odoo.exceptions import UserError

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    DOCUMENT_STATE_DRAFT,
    EDOC_PURPOSE_AJUSTE,
    EDOC_PURPOSE_DEVOLUCAO,
)

A_PRAZO = "1"
A_VISTA = "0"
SEM_PAGAMENTO = "90"
NFE_IN = "0"
NFE_OUT = "1"


class DocumentNfe(models.Model):
    _inherit = "l10n_br_fiscal.document"

    ##########################
    # NF-e tag: Cob
    ##########################

    nfe40_dup = fields.One2many(
        comodel_name="nfe.40.dup",
        compute="_compute_nfe40_dup",
        store=True,
        copy=False,
        readonly=False,
    )

    ##########################
    # NF-e tag: dup
    # Compute Methods
    ##########################

    @api.depends("move_ids", "move_ids.due_line_ids")
    def _compute_nfe40_dup(self):
        # 1st ensure nfe.40.dup model is already loaded as a concrete model:
        self.with_context(
            spec_schema="nfe", spec_version="40"
        )._register_remaining_schema_models_hook()
        for rec in self.filtered(lambda x: x._need_compute_nfe40_dup()):
            dups_vals = []
            for count, mov in enumerate(rec.move_ids.due_line_ids, 1):
                dups_vals.append(
                    {
                        "nfe40_nDup": str(count).zfill(3),
                        "nfe40_dVenc": mov.date_maturity,
                        "nfe40_vDup": mov.debit,
                    }
                )
            rec.nfe40_dup = [Command.delete(dup.id) for dup in rec.nfe40_dup]
            rec.nfe40_dup = [Command.create(dup) for dup in dups_vals]

    ##########################
    # NF-e tag: Pag
    ##########################

    nfe40_detPag = fields.One2many(
        comodel_name="nfe.40.detpag",
        compute="_compute_nfe40_detpag",
        store=True,
        readonly=False,
    )

    ##########################
    # NF-e tag: detPag
    # Compute Methods
    ##########################

    @api.depends(
        "issuer",
        "move_ids",
        "move_ids.payment_mode_id",
        "amount_financial_total",
        "nfe40_tpNF",
    )
    def _compute_nfe40_detpag(self):
        # 1st ensure nfe.40.pag model is already loaded as a concrete model:
        self.with_context(
            spec_schema="nfe", spec_version="40"
        )._register_remaining_schema_models_hook()
        for rec in self.filtered(lambda x: x._need_compute_nfe_tags()):
            if rec._is_without_payment():
                det_pag_vals = {
                    "nfe40_indPag": A_VISTA,
                    "nfe40_tPag": SEM_PAGAMENTO,
                    "nfe40_vPag": 0.00,
                }
            else:
                # TODO pode haver pagamento que uma parte é a vista
                # e outra a prazo, dividir em dois detPag nestes casos.
                det_pag_vals = {
                    "nfe40_indPag": A_PRAZO if rec._is_installment() > 0 else A_VISTA,
                    "nfe40_tPag": rec.move_ids.payment_mode_id.fiscal_payment_mode
                    or "",
                    "nfe40_vPag": rec.amount_financial_total,
                }
            detpag_current = {
                field: getattr(detpag, field, None)
                for detpag in rec.nfe40_detPag
                for field in det_pag_vals
            }
            if det_pag_vals != detpag_current:
                rec.nfe40_detPag = [
                    Command.delete(det_pag.id) for det_pag in rec.nfe40_detPag
                ]
                rec.nfe40_detPag = [Command.create(det_pag_vals)]

    ################################
    # Business Model Methods
    ################################

    def _is_installment(self):
        """checks if the payment is in cash (á vista) or in installments (a prazo)"""
        self.ensure_one()
        self.move_ids.due_line_ids.mapped("date_maturity")
        moves_terms = self.move_ids.due_line_ids.filtered(
            lambda move_line: (
                move_line.date_maturity and move_line.date_maturity > move_line.date
            )
        )
        return True if len(moves_terms) > 0 else False

    def _need_compute_nfe40_dup(self):
        if (
            self._need_compute_nfe_tags()
            and self.amount_financial_total > 0
            and self.nfe40_tpNF == NFE_OUT
            and self.document_type != "65"
            and self._is_installment()
        ):
            return True
        else:
            return False

    def _is_without_payment(self):
        if self.edoc_purpose in (EDOC_PURPOSE_DEVOLUCAO, EDOC_PURPOSE_AJUSTE):
            return True
        if not self.amount_financial_total:
            return True
        if self.nfe40_tpNF == NFE_IN:
            return True
        if not self.move_ids.payment_mode_id:
            return True
        if self.move_ids.payment_mode_id.fiscal_payment_mode == "90":
            return True
        else:
            return False

    @api.constrains("nfe40_detPag", "state_edoc")
    def _check_fiscal_payment_mode(self):
        for rec in self:
            if (
                rec.state_edoc == DOCUMENT_STATE_DRAFT
                or not rec._need_compute_nfe_tags()
                or rec._is_without_payment()
            ):
                continue

            if not rec.move_ids.payment_mode_id:
                raise UserError(_("Payment Mode cannot be empty for this NF-e/NFC-e"))
            if not rec.move_ids.payment_mode_id.fiscal_payment_mode:
                raise UserError(
                    _(
                        "Payment Mode %(mode)s should have "
                        "a Fiscal Payment Mode filled to be used in "
                        "the Fiscal Document!",
                        mode=rec.move_ids.payment_mode_id.name,
                    )
                )

    def _update_nfce_for_offline_contingency(self):
        res = super()._update_nfce_for_offline_contingency()
        if self.move_ids:
            copy_invoice = self.move_ids[0].copy()
            copy_invoice.action_post()
        return res

    ################################
    # Invoice in a foreign currency
    #
    # The fiscal document of the invoice keeps its amounts in the currency of the
    # invoice. The NF-e only accepts BRL, so it is exported from a copy of the
    # document, in memory, with the amounts in the currency of the company.
    ################################

    def _nfe_foreign_currency_rate(self):
        """How much a unit of the currency of the invoice is worth in the currency
        of the company, or False when there is nothing to convert."""
        self.ensure_one()
        if not isinstance(self.id, int) or self.imported_document:
            # the copy in memory is already converted, and an imported document
            # holds the amounts of its XML
            return False
        # whoever sends the NF-e may have no access to the invoices
        move = self.sudo().move_ids.filtered(
            lambda move: (
                move.currency_id != move.company_currency_id
                and move.invoice_currency_rate
            )
        )[:1]
        return move and 1 / move.invoice_currency_rate

    @contextmanager
    def _nfe_in_company_currency(self):
        """The document to export: itself or, for an invoice in a foreign currency,
        a copy in memory with the amounts in the currency of the company.

        The taxes are computed again from the converted prices: converting amounts
        that are already rounded would break the ``base x rate = tax`` check of the
        SEFAZ. The totals are the sums of the converted lines.

        All the copies in memory of a record share the same cache. It is cleared
        before and after, so that the copy starts from the amounts of the invoice
        and nobody else reads the converted ones.
        """
        self.ensure_one()
        rate = self._nfe_foreign_currency_rate()
        if not rate:
            yield self
            return
        self.env.invalidate_all()
        try:
            yield self._nfe_convert_to_company_currency(rate)
        finally:
            self.env.invalidate_all()

    def _nfe_convert_to_company_currency(self, rate):
        document = self.new(origin=self)
        payment_fields = [self._fields["nfe40_dup"], self._fields["nfe40_detPag"]]
        with self.env.protecting(payment_fields, document):
            for line in document.fiscal_line_ids:
                line._nfe_convert_to_company_currency(rate)
            if (
                document.company_id.delivery_costs == "total"
                or document.force_compute_delivery_costs_by_total
            ):
                # these totals are not computed from the lines
                for name in ("freight_value", "insurance_value", "other_value"):
                    document[f"amount_{name}"] = sum(
                        document.fiscal_line_ids.mapped(name)
                    )
            document._nfe_convert_payments(self, rate)
        return document

    def _nfe_convert_payments(self, origin, rate):
        """Convert the payment and make the installments add up to the total."""
        self.ensure_one()
        currency = self.currency_id
        total = self.amount_financial_total
        for payment in self.nfe40_detPag:
            if not currency.compare_amounts(
                payment.nfe40_vPag, origin.amount_financial_total
            ):
                payment.nfe40_vPag = total
            else:
                payment.nfe40_vPag = currency.round(payment.nfe40_vPag * rate)
        if not self.nfe40_dup:
            return
        # The installments are taken from the receivable lines, in the currency of
        # the company, or filled in the currency of the invoice.
        amounts = self.nfe40_dup.mapped("nfe40_vDup")
        if not currency.compare_amounts(sum(amounts), origin.amount_financial_total):
            for installment in self.nfe40_dup:
                installment.nfe40_vDup = currency.round(installment.nfe40_vDup * rate)
        # The rounding of each amount may leave a few cents of difference.
        self.nfe40_dup[-1].nfe40_vDup += currency.round(
            total - sum(self.nfe40_dup.mapped("nfe40_vDup"))
        )

    def _build_inf_nfe(self):
        with self._nfe_in_company_currency() as document:
            return super(DocumentNfe, document)._build_inf_nfe()

    def _document_comment(self):
        """The comments printed on the NF-e show its amounts, in BRL."""
        foreign = self.filtered(
            lambda document: (
                document._need_compute_nfe_tags()
                and document._nfe_foreign_currency_rate()
            )
        )
        for document in foreign:
            with document._nfe_in_company_currency() as converted:
                # a copy in memory computes the comments again from the operation
                converted.comment_ids = document.comment_ids
                for line in converted.fiscal_line_ids:
                    line.comment_ids = line._origin.comment_ids
                super(DocumentNfe, converted)._document_comment()
                values = {
                    name: converted[name]
                    for name in ("fiscal_additional_data", "customer_additional_data")
                }
                line_values = [
                    (line._origin, line.additional_data)
                    for line in converted.fiscal_line_ids
                ]
            document.write(values)
            for line, additional_data in line_values:
                line.additional_data = additional_data
        return super(DocumentNfe, self - foreign)._document_comment()
