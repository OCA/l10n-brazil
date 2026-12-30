# Copyright (C) 2009 - TODAY Renato Lima - Akretion
# Copyright (C) 2019 - TODAY Raphaël Valyi - Akretion
# Copyright (C) 2020 - TODAY Luis Felipe Mileo - KMEE
# Copyright 2026 - TODAY Escodoo - Marcel Savegnago <marcel.savegnago@escodoo.com.br>
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

from contextlib import contextmanager

from odoo import _, api, fields, models
from odoo.exceptions import UserError
from odoo.tools import frozendict

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    DOCUMENT_ISSUER_COMPANY,
    DOCUMENT_ISSUER_PARTNER,
    DOCUMENT_STATE_CANCEL,
    DOCUMENT_STATE_DRAFT,
    FISCAL_IN_OUT_ALL,
    FISCAL_OUT,
    MODELO_FISCAL_NFE,
    SITUACAO_EDOC_DENEGADA,
)

from .constants import (
    MOVE_TO_OPERATION,
)


class AccountMove(models.Model):
    _name = "account.move"
    _fiscal_decorator_model = "l10n_br_fiscal.document"
    _inherit = [
        _name,
        "l10n_br_account.decorator.mixin",
        "l10n_br_fiscal.report.filter.mixin",
    ]

    # an account.move has normally 0 or 1 related fiscal document:
    # - 0 when it is not related to a Brazilian company for instance.
    # - 1 otherwise (usually). In this case the _inherits system
    # makes it easy to edit all the fiscal document (lines) fields
    # through the account.move form.
    # in some rare cases an account.move may have several fiscal
    # documents (1 on each account.move.line). In this case
    # fiscal_document_id might be used only to sync the "main" fiscal
    # document (or the one currently imported or edited). In this case,
    # fiscal_document_ids contains all the line fiscal documents.
    _inherits = {_fiscal_decorator_model: "fiscal_document_id"}

    _order = "date DESC, name DESC"

    document_electronic = fields.Boolean(
        related="document_type_id.electronic",
        string="Electronic?",
    )

    fiscal_document_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.document",
        string="Fiscal Document",
        copy=False,
        ondelete="cascade",
        store=True,
        readonly=False,
        index="btree_not_null",
    )
    fiscal_document_status = fields.Char(
        string="Fiscal Status",
        compute="_compute_fiscal_document_status",
    )

    fiscal_document_ids = fields.One2many(
        comodel_name="l10n_br_fiscal.document",
        string="Fiscal Documents",
        compute="_compute_fiscal_document_ids",
        help="""In some rare cases (NFS-e, CT-e...) a single account.move
        may have several different fiscal documents related to its account.move.lines.
        """,
    )

    fiscal_document_import_pending = fields.Boolean(
        compute="_compute_fiscal_document_import_pending",
        help="The fiscal document was imported and its lines are not on this bill yet.",
    )

    fiscal_operation_type = fields.Selection(
        selection=FISCAL_IN_OUT_ALL,
        related=None,
        compute="_compute_fiscal_operation_type",
    )

    @api.onchange("partner_id")
    def _inverse_partner_id(self):
        for move in self:
            move.proxy_partner_id = move.partner_id

    @api.onchange("partner_shipping_id")
    def _inverse_partner_shipping_id(self):
        for move in self:
            move.proxy_partner_shipping_id = move.partner_shipping_id

    @api.onchange("company_id")
    def _inverse_company_id(self):
        for move in self:
            move.proxy_company_id = move.company_id

    # account.move.user_id is a related field pointing to invoice_user_id,
    # so it may not be present in create/write vals. We sync from
    # invoice_user_id directly to ensure proxy_user_id gets the value.
    @api.onchange("invoice_user_id")
    def _inverse_user_id(self):
        for move in self:
            move.proxy_user_id = move.invoice_user_id

    @api.model
    def _sync_proxy_fields_vals(self, vals):
        if "proxy_partner_id" not in vals and "partner_id" in vals:
            vals["proxy_partner_id"] = vals["partner_id"]
        if "proxy_partner_shipping_id" not in vals and "partner_shipping_id" in vals:
            vals["proxy_partner_shipping_id"] = vals["partner_shipping_id"]
        if "proxy_company_id" not in vals and "company_id" in vals:
            vals["proxy_company_id"] = vals["company_id"]
        if "proxy_user_id" not in vals and "invoice_user_id" in vals:
            vals["proxy_user_id"] = vals["invoice_user_id"]

    @api.model_create_multi
    def create(self, vals_list):
        for vals in vals_list:
            self._sync_proxy_fields_vals(vals)
            # Prevent Odoo's tax_totals widget from obliterating the fiscal
            # tax values: it adds every tax on top of the base, while ICMS, II,
            # PIS and COFINS are already inside the price of a fiscal document.
            if "tax_totals" in vals and (
                vals.get("fiscal_operation_id")
                or vals.get("imported_document")
                or self.env.context.get("force_fiscal_amount_recompute")
            ):
                vals.pop("tax_totals")
        return super().create(vals_list)

    def write(self, vals):
        self._sync_proxy_fields_vals(vals)
        # Pop tax_totals to prevent Odoo from overriding our tax lines on save
        if "tax_totals" in vals and (
            any(self.mapped("fiscal_operation_id"))
            or any(self.mapped("imported_document"))
            or self.env.context.get("force_fiscal_amount_recompute")
        ):
            vals.pop("tax_totals")

        res = super().write(vals)
        if "partner_id" in vals:
            self._onchange_ind_final()
        return res

    def _inverse_tax_totals(self):
        # Never let the tax_totals widget override the tax values of a fiscal
        # document: the widget's total is the base plus every tax, so applying
        # it rebuilds the payment term line from a total that no longer matches
        # the fiscal one and the entry stops balancing.
        if self.env.context.get("force_fiscal_amount_recompute"):
            # Import flow: the move is still being assembled and
            # imported_document may not be written yet, so skip the
            # inverse for the whole batch.
            return
        # Regular (UI) flow: run the standard inverse only for the moves
        # that carry no fiscal document.
        moves = self.filtered(
            lambda move: not move.fiscal_operation_id and not move.imported_document
        )
        return super(AccountMove, moves)._inverse_tax_totals()

    @api.onchange("company_id")
    def _onchange_company_id_br(self):
        if self.fiscal_document_id:
            self.fiscal_document_id.company_id = self.company_id

    # Also on the operation and the document type: each onchange rebuilds the
    # delegated fiscal document from the form values, without its partner, and
    # rules computed on it (ind_final of a non-contributor) need the partner.
    @api.onchange("partner_id", "fiscal_operation_id", "document_type_id")
    def _onchange_partner_id_br(self):
        if self.fiscal_document_id:
            self.fiscal_document_id.partner_id = self.partner_id

    @api.constrains("fiscal_document_id", "document_type_id")
    def _check_fiscal_document_type(self):
        for rec in self:
            if rec.document_type_id and not rec.fiscal_document_id:
                raise UserError(
                    self.env._(
                        "You cannot set a document type when the move has no"
                        " Fiscal Document!"
                    )
                )

    @api.depends("line_ids", "fiscal_document_id")
    def _compute_fiscal_document_ids(self):
        for move in self:
            docs = move.fiscal_document_id
            for line in move.invoice_line_ids:
                docs |= line.document_id
            move.fiscal_document_ids = docs

    @api.depends("move_type", "fiscal_operation_id")
    def _compute_fiscal_operation_type(self):
        for inv in self:
            if inv.move_type == "entry":
                # if it is a Journal Entry there is nothing to do.
                inv.fiscal_operation_type = False
                continue
            if inv.fiscal_operation_id:
                inv.fiscal_operation_type = (
                    inv.fiscal_operation_id.fiscal_operation_type
                )
            else:
                inv.fiscal_operation_type = MOVE_TO_OPERATION[inv.move_type]

    @api.model
    def _get_fiscal_lines_field_name(self):
        return "invoice_line_ids"

    def _get_report_fiscal_totals(self):
        # _inherits brings the fields of the fiscal document, not its methods
        self.ensure_one()
        return (
            self.fiscal_document_id._get_report_fiscal_totals()
            if self.fiscal_document_id
            else False
        )

    @api.onchange("ind_final")
    def _onchange_ind_final(self):
        """Propagate ind_final from the invoice header to its lines.

        The document mixin defines the same onchange on
        l10n_br_fiscal.document, but account.move uses _inherits (not
        _inherit) to delegate to the fiscal document, so the mixin's
        @api.onchange never fires in the account.move Form context.
        We must re-declare it here so the Form triggers it when
        ind_final changes (e.g. after a partner_id change that
        recomputes ind_final via _compute_ind_final).
        """
        for line in self.invoice_line_ids:
            if line.ind_final != self.ind_final:
                line.ind_final = self.ind_final

    def ensure_one_doc(self):
        self.ensure_one()
        if len(self.fiscal_document_ids) > 1:
            raise UserError(
                self.env._(
                    "More than 1 fiscal document!"
                    "You should open the fiscal view"
                    "and perform the action on each document!"
                )
            )

    @api.model
    def default_get(self, fields_list):
        defaults = super().default_get(fields_list)
        move_type = self.env.context.get("default_move_type", "out_invoice")
        if move_type and move_type != "entry":
            defaults["fiscal_operation_type"] = MOVE_TO_OPERATION[move_type]
            if defaults["fiscal_operation_type"] == FISCAL_OUT:
                defaults["issuer"] = DOCUMENT_ISSUER_COMPANY
            else:
                defaults["issuer"] = DOCUMENT_ISSUER_PARTNER
        return defaults

    @api.model
    def _get_view_cache_key(self, view_id=None, view_type="form", **options):
        """Separate cached views whose fiscal line edit mode differs."""
        key = super()._get_view_cache_key(view_id, view_type, **options)
        is_br = self.env.company.country_id.code == "BR"
        if view_type != "form" or not is_br:
            return key + (is_br,)
        return key + (
            is_br,
            self.env.user.has_group("l10n_br_account.group_line_fiscal_detail"),
            bool(self.env.context.get("force_line_fiscal_detail")),
        )

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if self.env.company.country_id.code != "BR" or view_type != "form":
            return arch, view
        if view_type == "form" and self.env.company.country_id.code == "BR":
            arch = self.env["l10n_br_fiscal.document.line"].inject_fiscal_fields(arch)

        # The Brazilian footer already shows the document totals computed by the
        # fiscal engine. The native widget recomputes them with its own rules and
        # adds the price included taxes (ICMS, PIS, COFINS, IBS, CBS) on top of a
        # subtotal that already carries them, so it must not be displayed.
        # "attrs" was dropped in Odoo 17.0: the modifier is now a plain attribute.
        for tax_totals_node in arch.xpath(
            "//field[@name='tax_totals'][@widget='account-tax-totals-field']"
        ):
            tax_totals_node.set("invisible", "1")

        if view_type == "form" and (
            self.env.user.has_group("l10n_br_account.group_line_fiscal_detail")
            or self.env.context.get("force_line_fiscal_detail")
        ):
            for sub_tree_node in arch.xpath("//field[@name='invoice_line_ids']/list"):
                sub_tree_node.attrib["editable"] = ""

        return arch, view

    @api.depends(
        # "line_ids.matched_debit_ids.debit_move_id.move_id.payment_id.is_matched",
        "line_ids.matched_debit_ids.debit_move_id.move_id.line_ids.amount_residual",
        "line_ids.matched_debit_ids.debit_move_id.move_id.line_ids.amount_residual_currency",
        # "line_ids.matched_credit_ids.credit_move_id.move_id.payment_id.is_matched",
        "line_ids.matched_credit_ids.credit_move_id.move_id.line_ids.amount_residual",
        "line_ids.matched_credit_ids.credit_move_id.move_id.line_ids.amount_residual_currency",
        "line_ids.balance",
        "line_ids.currency_id",
        "line_ids.amount_currency",
        "line_ids.amount_residual",
        "line_ids.amount_residual_currency",
        # "line_ids.payment_id.state",
        "line_ids.full_reconcile_id",
        "state",
        "direction_sign",
        "fiscal_operation_id",
        "fiscal_line_ids.cfop_id",
        "fiscal_line_ids.fiscal_amount_untaxed",
        "fiscal_line_ids.fiscal_amount_tax",
        "invoice_line_ids.cfop_id",
        "invoice_line_ids.price_subtotal",
        "invoice_line_ids.price_total",
    )
    def _compute_amount(self):
        result = super()._compute_amount()
        for move in self.filtered(lambda m: m.fiscal_operation_id):
            sign = -move.direction_sign
            is_finance = lambda line: (  # noqa: E731
                line.display_type == "product"
                and (not line.cfop_id or line.cfop_id.finance_move)
            )
            inv_line_ids = move.line_ids.filtered(is_finance)
            if not inv_line_ids and move.invoice_line_ids:
                # Odoo 17+ builds the journal items on save: a move not saved
                # yet has no line_ids and no fiscal document line, so the
                # totals come from the invoice lines until then (the core
                # shows them through the tax_totals widget, hidden here).
                product_lines = move.invoice_line_ids.filtered(is_finance)
                untaxed = sum(product_lines.mapped("price_subtotal"))
                total = sum(product_lines.mapped("price_total"))
                move.amount_untaxed = untaxed
                move.amount_tax = total - untaxed
                move.amount_untaxed_signed = sign * untaxed
                move.amount_untaxed_in_currency_signed = sign * untaxed
                move.amount_tax_signed = sign * (total - untaxed)
                move.amount_total = total
                continue
            move.amount_untaxed = sum(inv_line_ids.mapped("fiscal_amount_untaxed"))
            move.amount_tax = sum(inv_line_ids.mapped("fiscal_amount_tax"))
            move.amount_untaxed_signed = sign * sum(
                inv_line_ids.mapped("fiscal_amount_untaxed")
            )
            move.amount_untaxed_in_currency_signed = sign * sum(
                inv_line_ids.mapped("fiscal_amount_untaxed")
            )
            move.amount_tax_signed = sign * sum(
                inv_line_ids.mapped("fiscal_amount_tax")
            )
            move.amount_total = sum(inv_line_ids.mapped("fiscal_amount_total"))

        return result

    @api.depends("document_type_id")
    def _compute_l10n_latam_document_type(self):
        """Override to map fiscal document_type_id to l10n_latam_document_type_id.

        Optional compatibility: this module does not depend on
        l10n_latam_invoice_document; the mapping only runs when it is installed.
        When l10n_latam_invoice_document is installed, it requires
        l10n_latam_document_type_id for posted invoices on journals that use documents.
        This override ensures that when a fiscal document_type_id is set
        (from l10n_br_fiscal), the corresponding l10n_latam_document_type_id is also
        set based on matching code.
        """
        # Store current values to avoid clearing them
        current_values = {move.id: move.l10n_latam_document_type_id for move in self}

        if hasattr(super(), "_compute_l10n_latam_document_type"):
            super()._compute_l10n_latam_document_type()

        # Only proceed if l10n_latam_invoice_document is installed
        if "l10n_latam.document.type" not in self.env:
            return

        # Restore values that were set but cleared by super()
        for move in self:
            if current_values[move.id] and not move.l10n_latam_document_type_id:
                move.l10n_latam_document_type_id = current_values[move.id]

        # The fiscal document_type_id is the source of truth: the upstream compute
        # picks the first available LATAM type (NF-e), which is wrong for any
        # other fiscal type (NFS-e, NFC-e...), so the LATAM type follows the
        # fiscal one while the invoice can still be edited.
        for move in self.filtered(
            lambda m: m.document_type_id and m.state == "draft" and not m.posted_before
        ):
            latam_doc_type = self._find_latam_document_type(
                move.document_type_id, move.company_id
            )
            if latam_doc_type and move.l10n_latam_document_type_id != latam_doc_type:
                move.l10n_latam_document_type_id = latam_doc_type

    @api.model
    def _find_latam_document_type(self, document_type, company):
        # A Brazilian company may have another fiscal country (demo data), so
        # the company country wins when it is BR.
        country = (
            company.country_id
            if company.country_id.code == "BR"
            else company.account_fiscal_country_id
        )
        return self.env["l10n_latam.document.type"].search(
            [
                ("code", "=", document_type.code),
                ("country_id", "=", country.id),
            ],
            limit=1,
        )

    def _compute_imported_terms(self):
        self.ensure_one()
        pass  # meant to be overriden

    @api.depends(
        "invoice_payment_term_id",
        "invoice_date",
        "currency_id",
        "amount_total_in_currency_signed",
        "invoice_date_due",
        "invoice_line_ids.cfop_id",
        "amount_financial_total",
    )
    def _compute_needed_terms(self):
        """
        Similar to the _compute_needed_terms super method in the account module,
        but ensure moves are balanced in Brazil when there is a fiscal_operation_id.
        """
        res = None
        invoices_with_fiscal_op = self.filtered(lambda inv: inv.fiscal_operation_id)
        invoices_without_fiscal_op = self - invoices_with_fiscal_op
        if invoices_without_fiscal_op:
            res = super(AccountMove, invoices_without_fiscal_op)._compute_needed_terms()

        for invoice in invoices_with_fiscal_op:
            is_draft = invoice.id != invoice._origin.id
            invoice.needed_terms = {}
            invoice.needed_terms_dirty = True
            sign = 1 if invoice.is_inbound(include_receipts=True) else -1
            if invoice.is_invoice(True) and invoice.invoice_line_ids:
                if invoice.imported_document:
                    invoice._compute_imported_terms()
                elif invoice.invoice_payment_term_id:
                    if is_draft:
                        tax_amount_currency = 0.0
                        untaxed_amount_currency = 0.0
                        untaxed_amount = 0.0
                        for line in invoice.invoice_line_ids:
                            if line.cfop_id and not line.cfop_id.finance_move:
                                pass
                            else:
                                untaxed_amount_currency += line.price_subtotal
                                untaxed_amount += invoice.company_currency_id.round(
                                    line.price_subtotal / line.currency_rate
                                )
                        tax_amount = tax_amount_currency
                    else:
                        tax_amount_currency = tax_amount = 0.0
                        untaxed_amount_currency = invoice.amount_financial_total * sign
                        # the other lines of the entry in the company currency
                        untaxed_amount = invoice.amount_total_signed
                    invoice_payment_terms = (
                        invoice.invoice_payment_term_id._compute_terms(
                            date_ref=invoice.invoice_date
                            or invoice.date
                            or fields.Date.context_today(invoice),
                            currency=invoice.currency_id,
                            tax_amount_currency=tax_amount_currency,
                            tax_amount=tax_amount,
                            untaxed_amount_currency=untaxed_amount_currency,
                            untaxed_amount=untaxed_amount,
                            company=invoice.company_id,
                            sign=sign,
                        )
                    )
                    for term in invoice_payment_terms["line_ids"]:
                        key = frozendict(
                            {
                                "move_id": invoice.id,
                                "date_maturity": fields.Date.to_date(term.get("date")),
                                "discount_date": invoice_payment_terms.get(
                                    "discount_date"
                                ),
                                # "discount_percentage": invoice_payment_terms.get(
                                #     "discount_percentage"
                                # ),
                            }
                        )
                        values = {
                            "balance": term.get("company_amount"),
                            "amount_currency": term.get("foreign_amount"),
                            "discount_amount_currency": invoice_payment_terms.get(
                                "discount_amount_currency"
                            )
                            or 0.0,
                            "discount_balance": invoice_payment_terms.get(
                                "discount_balance"
                            )
                            or 0.0,
                            "discount_date": invoice_payment_terms.get("discount_date"),
                            # "discount_percentage": invoice_payment_terms.get(
                            #     "discount_percentage"
                            # ),
                        }
                        if key not in invoice.needed_terms:
                            invoice.needed_terms[key] = values
                        else:
                            invoice.needed_terms[key]["balance"] += values["balance"]
                            invoice.needed_terms[key]["amount_currency"] += values[
                                "amount_currency"
                            ]
                if not invoice.needed_terms:
                    invoice.needed_terms = {}
                    invoice.needed_terms[
                        frozendict(
                            {
                                "move_id": invoice.id,
                                "date_maturity": fields.Date.to_date(
                                    invoice.invoice_date_due
                                ),
                                "discount_date": False,
                                # "discount_percentage": 0,
                            }
                        )
                    ] = {
                        "balance": invoice.amount_total_signed,
                        "amount_currency": invoice.amount_total_in_currency_signed,
                    }
        return res

    def _get_protected_vals(self, vals, records):
        """
        Overriden to deal with _inherits and the fiscal document(.line)
        WARNING: override is not calling the super method! (TODO fix if possible)
        """
        protected = set()
        for fname in vals:
            if fname == "tax_totals":
                # Skip protecting tax_totals since it is updated explicitly
                # after create/write, same as the native override this one
                # replaces. Protecting it here freezes the whole group of
                # computed fields sharing its @api.depends, including the
                # totals the accounting engine needs to recompute to keep the
                # entry balanced.
                continue
            if (
                records._name == "account.move"
                and records.fiscal_document_id
                and records.fiscal_document_id._fields.get(fname)
            ) or (
                records._name == "account.move.line"
                and records.fiscal_document_line_id
                and records.fiscal_document_line_id._fields.get(fname)
            ):
                continue
            field = records._fields[fname]
            if field.inverse or (field.compute and not field.readonly):
                protected.update(self.pool.field_computed.get(field, [field]))
        return [(protected, rec) for rec in records] if protected else []

    @contextmanager
    def _sync_dynamic_lines(self, container):
        with self._disable_recursion(container, "skip_invoice_sync") as disabled:
            if disabled:
                yield
                return
        with super()._sync_dynamic_lines(container):
            yield
        self.update_payment_term_number()

    @contextmanager
    def _sync_tax_lines(self, container):
        with super()._sync_tax_lines(container):
            yield
        self._sync_fiscal_product_amounts(container)

    def _sync_fiscal_product_amounts(self, container):
        moves = container["records"].filtered(
            lambda move: move.fiscal_operation_id and move.is_invoice(True)
        )
        lines = moves.line_ids.filtered(lambda line: line.display_type == "product")
        amount_currency_field = lines._fields["amount_currency"]
        for line in lines:
            if self.env.is_protected(amount_currency_field, line):
                continue
            amount_currency = (
                line._fiscal_unsigned_amount_currency() * line.move_id.direction_sign
            )
            if line.currency_id.compare_amounts(line.amount_currency, amount_currency):
                line.amount_currency = amount_currency
            if line.currency_id == line.company_id.currency_id:
                if line.company_id.currency_id.compare_amounts(
                    line.balance, amount_currency
                ):
                    line.balance = amount_currency
        if lines:
            self.env.add_to_compute(lines._fields["debit"], lines)
            self.env.add_to_compute(lines._fields["credit"], lines)

    def update_payment_term_number(self):
        for move in self.filtered(
            lambda m: m.fiscal_operation_id and m.is_invoice(include_receipts=True)
        ):
            payment_term_lines_sorted = move.line_ids.filtered(
                lambda line: line.display_type == "payment_term"
            ).sorted(key=lambda line: line.date_maturity)
            total = len(payment_term_lines_sorted)
            for idx, line in enumerate(payment_term_lines_sorted, start=1):
                number = f"{idx}-{total}"
                # payment_term_number feeds the stored _compute_name of the aml;
                # only write (and re-trigger the rename) when it actually changes.
                if line.payment_term_number != number:
                    line.with_context(skip_invoice_sync=True).write(
                        {"payment_term_number": number}
                    )

    def unlink(self):
        """Allow to delete draft or cancelled invoices"""
        unlink_moves = self.env["account.move"]
        unlink_documents = self.env["l10n_br_fiscal.document"]
        for move in self:
            if not move.exists():
                continue
            if move.fiscal_document_id and move.fiscal_document_id:
                unlink_documents |= move.fiscal_document_id
            unlink_moves |= move
        result = super(AccountMove, unlink_moves).unlink()
        unlink_documents.unlink()
        return result

    @api.depends("move_type", "fiscal_operation_id")
    def _compute_journal_id(self):
        fisc_operation_driven = self.filtered(
            lambda move: (
                move.fiscal_operation_id and move.fiscal_operation_id.journal_id
            )
        )
        for move in fisc_operation_driven:
            move.journal_id = self.fiscal_operation_id.journal_id
        return super(AccountMove, self - fisc_operation_driven)._compute_journal_id()

    def open_fiscal_document(self):
        """
        If there is only 1 fiscal document (usual case), open
        the fiscal form view for it.
        Open the tree view in the case of several fiscal documents.
        """
        self.ensure_one()

        # doubt: is this in/out/all action selection relevant?
        if self.env.context.get("move_type") == "out_invoice":
            xmlid = "l10n_br_fiscal.document_out_action"
        elif self.env.context.get("move_type") == "in_invoice":
            xmlid = "l10n_br_fiscal.document_in_action"
        else:
            xmlid = "l10n_br_fiscal.document_all_action"
        action = self.env["ir.actions.act_window"]._for_xml_id(xmlid)

        if len(self.fiscal_document_ids) == 1:
            view_id = (
                self.fiscal_document_ids.get_formview_id()
                or self.env.ref("l10n_br_fiscal.document_form").id
            )
            form_view = [(view_id, "form")]
            if "views" in action:
                action["views"] = form_view + [
                    (state, view) for state, view in action["views"] if view != "form"
                ]
            else:
                action["views"] = form_view
            action["res_id"] = self.fiscal_document_ids[0].id
        else:
            action["domain"] = [("id", "in", self.fiscal_document_ids.ids)]
        return action

    @api.depends("fiscal_document_id", "fiscal_document_id.state_edoc")
    def _compute_fiscal_document_status(self):
        """Show the fiscal situation on the invoice list.

        A bill with no linked document leaves the column empty.
        """
        labels = dict(
            self.env["l10n_br_fiscal.document"]
            ._fields["state_edoc"]
            ._description_selection(self.env)
        )
        for move in self:
            if not move.fiscal_document_id:
                move.fiscal_document_status = False
            else:
                move.fiscal_document_status = labels.get(
                    move.state_edoc, move.state_edoc or ""
                )

    def _imported_partner_document_cancelled_at_source(self):
        """Posted bills whose imported partner document was cancelled."""
        return self.filtered(
            lambda move: (
                move.state == "posted"
                and move.state_edoc == DOCUMENT_STATE_CANCEL
                and move.imported_document
                and move.issuer == DOCUMENT_ISSUER_PARTNER
            )
        )

    def button_draft(self):
        """Set the move to draft state, handling fiscal documents."""
        if self.env.context.get("in_button_cancel"):
            # Odoo 17 core button_cancel() calls button_draft() to reset posted
            # moves before cancelling them. Skip back2draft so the fiscal
            # document keeps the state button_cancel left it in: cancelled
            # when this company issued it, unchanged for an imported supplier
            # document.
            return super().button_draft()
        if self._imported_partner_document_cancelled_at_source():
            raise UserError(
                self.env._(
                    "You cannot reset this bill to draft because its fiscal "
                    "document was cancelled at the source. Settle it with a "
                    "credit note."
                )
            )
        # Process fiscal documents first to sync their state (the fiscal
        # document refuses back2draft when its cancellation is registered in SEFAZ)
        for move in self.filtered(lambda d: d.document_type_id):
            # Sync fiscal document state (this is idempotent)
            # Pass in_button_draft context to prevent document.py from
            # calling button_draft again (which would cause double super call)
            move.fiscal_document_ids.filtered(
                lambda d: d.state_edoc != DOCUMENT_STATE_DRAFT
            ).with_context(in_button_draft=True).action_document_back2draft()
        return super().button_draft()

    def action_register_payment(self):
        if self._imported_partner_document_cancelled_at_source():
            raise UserError(
                self.env._(
                    "You cannot pay this bill because its fiscal document "
                    "was cancelled at the source. Settle it with a credit note."
                )
            )
        return super().action_register_payment()

    def action_document_send(self):
        for invoice in self.filtered(lambda d: d.document_type_id):
            if hasattr(invoice.fiscal_document_ids, "action_document_send"):
                invoice.fiscal_document_ids.action_document_send()
            # FIXME: na migração para a v14 foi permitido o post antes do envio
            #  para destravar a migração, mas poderia ser cogitado de obrigar a
            #  transmissão antes do post novamente como na v12.
            # for invoice in invoices:
            #     invoice.move_id.post(invoice=invoice)

    def action_document_cancel(self):
        for move in self.filtered(lambda d: d.document_type_id):
            move.ensure_one_doc()
            return move.fiscal_document_id.action_document_cancel()

    def action_document_correction(self):
        for move in self.filtered(lambda d: d.document_type_id):
            move.ensure_one_doc()
            return move.fiscal_document_id.action_document_correction()

    def action_document_invalidate(self):
        for move in self.filtered(lambda d: d.document_type_id):
            move.ensure_one_doc()
            return move.fiscal_document_id.action_document_invalidate()

    def action_document_back2draft(self):
        """Sets fiscal document to draft state and cancel and set to draft
        the related invoice for both documents remain equivalent state."""
        for move in self.filtered(lambda d: d.document_type_id):
            # Avoid recursive calls - skip button_cancel if we're already in
            # button_cancel flow (in_button_cancel context is set)
            if not self.env.context.get("in_button_cancel"):
                move.with_context(in_button_cancel=True).button_cancel()
            move.button_draft()

    def action_view_invoice(self):
        for move in self.filtered(lambda d: d.document_type_id):
            move.ensure_one_doc()
            return move.fiscal_document_id.action_view_invoice()

    def _post(self, soft=True):
        for move in self.with_context(skip_post=True):
            move.fiscal_document_ids.filtered(
                lambda d: d.document_type_id
            ).action_document_confirm()

        if "l10n_latam.document.type" in self.env:
            for move in self.filtered(
                lambda m: (
                    m.l10n_latam_use_documents
                    and not m.l10n_latam_document_type_id
                    and m.state == "draft"
                )
            ):
                # Try to find a matching document type by fiscal document type code
                if move.document_type_id:
                    latam_doc_type = self.env["l10n_latam.document.type"].search(
                        [
                            ("code", "=", move.document_type_id.code),
                            (
                                "country_id",
                                "=",
                                move.company_id.account_fiscal_country_id.id,
                            ),
                        ],
                        limit=1,
                    )
                    if latam_doc_type:
                        move.l10n_latam_document_type_id = latam_doc_type
                        continue
                # Fallback: search for available document types directly
                # (l10n_latam_available_document_type_ids may not be computed yet)
                internal_types = []
                if move.move_type in ["out_refund", "in_refund"]:
                    internal_types = ["credit_note"]
                elif move.move_type in ["out_invoice", "in_invoice"]:
                    internal_types = ["invoice", "debit_note"]
                if move.debit_origin_id:
                    internal_types = ["debit_note"]
                internal_types += ["all"]
                latam_doc_type = self.env["l10n_latam.document.type"].search(
                    [
                        ("internal_type", "in", internal_types),
                        (
                            "country_id",
                            "=",
                            move.company_id.account_fiscal_country_id.id,
                        ),
                    ],
                    limit=1,
                )
                if latam_doc_type:
                    move.l10n_latam_document_type_id = latam_doc_type
                else:
                    # Last resort: find ANY document type for the country
                    # If company country is BR but fiscal country is different,
                    # use BR document types
                    country = move.company_id.account_fiscal_country_id
                    if (
                        move.company_id.country_id
                        and move.company_id.country_id.code == "BR"
                    ):
                        country = move.company_id.country_id
                    latam_doc_type = self.env["l10n_latam.document.type"].search(
                        [
                            (
                                "country_id",
                                "=",
                                country.id,
                            ),
                        ],
                        limit=1,
                    )
                    if latam_doc_type:
                        move.l10n_latam_document_type_id = latam_doc_type
        return super()._post(soft=soft)

    def view_xml(self):
        self.ensure_one_doc()
        return self.fiscal_document_id.view_xml()

    def view_pdf(self):
        self.ensure_one_doc()
        return self.fiscal_document_id.view_pdf()

    def action_send_email(self):
        self.ensure_one_doc()
        return self.fiscal_document_id.action_send_email()

    def action_check_status(self):
        """Ask the SEFAZ about the fiscal documents of the selected invoices.

        Soft dependency: the consult lives in l10n_br_fiscal_edi, which this
        module does not depend on.
        """
        without_document = self.filtered(
            lambda move: not move.fiscal_document_ids
        ).mapped("display_name")
        documents = self.mapped("fiscal_document_ids")
        if not hasattr(documents, "action_check_status"):
            raise UserError(
                _(
                    "Asking the SEFAZ about a document needs the electronic "
                    "fiscal document module installed."
                )
            )
        result = documents.action_check_status()
        notes = []
        if without_document:
            notes.append(
                _("Without a fiscal document: %s") % "; ".join(without_document)
            )
        settled_by_hand = self._settled_moves_no_longer_valid()
        if settled_by_hand:
            notes.append(
                _("Paid and no longer valid at the SEFAZ, settle by hand: %s")
                % "; ".join(settled_by_hand.mapped("display_name"))
            )
            result["params"]["type"] = "warning"
            result["params"]["sticky"] = True
        if notes:
            result["params"]["message"] = "\n".join(
                filter(None, [result["params"]["message"], *notes])
            )
        return result

    def _settled_moves_no_longer_valid(self):
        void_states = (DOCUMENT_STATE_CANCEL, SITUACAO_EDOC_DENEGADA)
        settled_payment_states = ("in_payment", "paid", "partial")
        return self.filtered(
            lambda move: (
                move.payment_state in settled_payment_states
                and any(
                    document.state_edoc in void_states
                    for document in move.fiscal_document_ids
                )
            )
        )

    @api.constrains("state")
    def _check_l10n_latam_documents(self):
        """Auto-assign l10n_latam document type for Brazilian companies, then
        let upstream validation run.

        When l10n_latam_invoice_document is installed, posting invoices requires
        l10n_latam_document_type_id on journals that use documents. Instead of
        raising an error, this override auto-assigns a document type for Brazilian
        companies (where fiscal documents are electronic and numbering is automatic).

        For non-Brazilian companies, the auto-assign is skipped and the upstream
        constraint runs unchanged, preserving full validation (including document
        number checks) for other Latin American localizations in multi-localization
        databases.
        """
        if "l10n_latam.document.type" not in self.env:
            return
        for move in self.filtered(
            lambda x: (
                x.l10n_latam_use_documents
                and x.state == "posted"
                and not x.l10n_latam_document_type_id
                and x.company_id.country_id.code == "BR"
            )
        ):
            # Try to find a matching document type
            latam_doc_type = False
            if move.document_type_id:
                latam_doc_type = self.env["l10n_latam.document.type"].search(
                    [
                        ("code", "=", move.document_type_id.code),
                        (
                            "country_id",
                            "=",
                            move.company_id.account_fiscal_country_id.id,
                        ),
                    ],
                    limit=1,
                )
            if not latam_doc_type:
                internal_types = []
                if move.move_type in ["out_refund", "in_refund"]:
                    internal_types = ["credit_note"]
                elif move.move_type in ["out_invoice", "in_invoice"]:
                    internal_types = ["invoice", "debit_note"]
                if move.debit_origin_id:
                    internal_types = ["debit_note"]
                internal_types += ["all"]
                latam_doc_type = self.env["l10n_latam.document.type"].search(
                    [
                        ("internal_type", "in", internal_types),
                        (
                            "country_id",
                            "=",
                            move.company_id.account_fiscal_country_id.id,
                        ),
                    ],
                    limit=1,
                )
            if not latam_doc_type:
                # Last resort: find ANY document type for Brazil
                latam_doc_type = self.env["l10n_latam.document.type"].search(
                    [("country_id", "=", move.company_id.country_id.id)],
                    limit=1,
                )
            if latam_doc_type:
                move.l10n_latam_document_type_id = latam_doc_type

        # Let upstream validation run only for non-Brazilian companies.
        # Brazilian companies use electronic document numbering managed by
        # l10n_br_fiscal, so the upstream manual document number check would
        # raise false positives on demo data and is irrelevant for Brazil.
        # For other Latin American localizations in multi-localization databases,
        # the original validation (document type + document number) runs unchanged.
        non_br_moves = self.filtered(lambda m: m.company_id.country_id.code != "BR")
        if non_br_moves:
            super(AccountMove, non_br_moves)._check_l10n_latam_documents()

    def copy_data(self, default=None):
        res = super().copy_data(default=default)
        for move, values in zip(self, res, strict=False):
            if not values.get("fiscal_operation_id"):
                values["fiscal_operation_id"] = move.fiscal_operation_id.id
            if not values.get("document_type_id"):
                values["document_type_id"] = move.document_type_id.id
        return res

    def _reverse_moves(self, default_values_list=None, cancel=False):
        new_moves = super()._reverse_moves(
            default_values_list=default_values_list, cancel=cancel
        )
        force_fiscal_operation_id = False
        if self.env.context.get("force_fiscal_operation_id"):
            force_fiscal_operation_id = self.env["l10n_br_fiscal.operation"].browse(
                self.env.context.get("force_fiscal_operation_id")
            )
        for record in new_moves:
            if not record.document_type_id:
                continue

            source_move = record.reversed_entry_id
            if not source_move:
                continue

            # Fallback to source move's operation if not copied
            source_op = source_move.fiscal_operation_id
            if not source_op:
                raise UserError(
                    self.env._("""Document without Fiscal Operation! \n Force one!""")
                )

            if (
                not force_fiscal_operation_id
                and not source_op.return_fiscal_operation_id
            ):
                raise UserError(
                    self.env._(
                        """Document without Return Fiscal Operation! \n Force one!"""
                    )
                )

            record.fiscal_operation_id = (
                force_fiscal_operation_id or source_op.return_fiscal_operation_id
            )

            # Match lines between reversed move and source move
            # In reversal, order is usually preserved.
            if len(record.invoice_line_ids) == len(source_move.invoice_line_ids):
                matched_lines = zip(
                    record.invoice_line_ids, source_move.invoice_line_ids, strict=False
                )
            else:
                # Fallback to empty source lines if count mismatch (unlikely)
                matched_lines = [
                    (line, self.env["account.move.line"])
                    for line in record.invoice_line_ids
                ]

            for line, _source_line in matched_lines:
                # Use the line's fiscal operation if set, otherwise fallback to
                # the source move's operation (handles cases where line fiscal
                # operation is not set, e.g., when modifying posted moves)
                line_fiscal_op = line.fiscal_operation_id or source_op

                if (
                    not force_fiscal_operation_id
                    and not line_fiscal_op.return_fiscal_operation_id
                ):
                    raise UserError(
                        self.env._(
                            """Line without Return Fiscal Operation! \n
                            Please force one! \n%(name)s""",
                            name=line.name,
                        )
                    )

                line.fiscal_operation_id = (
                    force_fiscal_operation_id
                    or line_fiscal_op.return_fiscal_operation_id
                )

            # This method is in l10n_br_fiscal_subsequent_document module, the IF
            # is necessary to avoid a 'glue module' or direct dependence.
            if hasattr(record.fiscal_document_id, "_document_reference"):
                # Add the related document to the NF-e.
                # this is required for correct xml validation
                if record.document_type_id and record.document_type_id.code in (
                    MODELO_FISCAL_NFE
                ):
                    record.fiscal_document_id._document_reference(
                        record.reversed_entry_id.fiscal_document_id
                    )

        return new_moves

    def _cancel_keeps_fiscal_document(self):
        """An imported supplier document stays as the source left it.

        Cancelling the vendor bill must not cancel a document the partner
        issued. A document this company issued is still cancelled with the
        bill.
        """
        self.ensure_one()
        return bool(self.imported_document and self.issuer == DOCUMENT_ISSUER_PARTNER)

    def button_cancel(self):
        for doc in self.filtered(lambda d: d.document_type_id):
            if doc._cancel_keeps_fiscal_document():
                continue
            if hasattr(doc.fiscal_document_id, "action_document_cancel"):
                doc.fiscal_document_id.action_document_cancel()
        return super(
            AccountMove, self.with_context(in_button_cancel=True)
        ).button_cancel()

    def _importable_invoice_lines(self):
        """Product lines that can be paired with an imported fiscal line."""
        return self.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
        )

    def _fiscal_lines_already_applied(self):
        """True when the bill has exactly the document's fiscal lines."""
        self.ensure_one()
        if not self.imported_document or not self.fiscal_document_id:
            return False
        lines = self._importable_invoice_lines()
        fiscal_lines = self.fiscal_document_id.fiscal_line_ids
        # An extra product line without a fiscal line is outside the ID set,
        # so the comparison alone would still look complete.
        return (
            bool(lines)
            and len(lines) == len(fiscal_lines)
            and set(lines.fiscal_document_line_id.ids) == set(fiscal_lines.ids)
        )

    @api.depends(
        "imported_document",
        "fiscal_document_id",
        "fiscal_document_id.fiscal_line_ids",
        "invoice_line_ids",
        "invoice_line_ids.fiscal_document_line_id",
        "invoice_line_ids.display_type",
    )
    def _compute_fiscal_document_import_pending(self):
        for move in self:
            move.fiscal_document_import_pending = bool(
                move.imported_document
                and move.fiscal_document_id
                and not move._fiscal_lines_already_applied()
            )

    def button_import_fiscal_document(self):
        """
        Import move fields and invoice lines from
        the fiscal_document_id record if there is any new line
        to import.
        You can typically set fiscal_document_id to some l10n_br_fiscal.document
        record that was imported previously and import its lines into the
        current move.

        An official imported document replaces the current product lines.
        ``import_fiscal_document`` would append a second set of lines.
        """
        for move in self:
            if move.state != "draft":
                raise UserError(self.env._("Cannot import in non draft Account Move!"))
            if move.imported_document:
                if move._fiscal_lines_already_applied():
                    raise UserError(
                        self.env._(
                            "The imported fiscal document is already applied "
                            "to this bill."
                        )
                    )
                move._apply_imported_fiscal_document(
                    move.fiscal_document_id,
                    confirm_divergence=False,
                )
                continue
            if (
                move.partner_id
                and move.partner_id != move.fiscal_document_id.partner_id
            ):
                raise UserError(self.env._("Partner mismatch!"))
            if (
                MOVE_TO_OPERATION[move.move_type]
                != move.fiscal_document_id.fiscal_operation_type
            ):
                raise UserError(self.env._("Fiscal Operation Type mismatch!"))
            if move.company_id != move.fiscal_document_id.company_id:
                raise UserError(self.env._("Company mismatch!"))

            move_fiscal_lines = set(
                move.invoice_line_ids.mapped("fiscal_document_line_id")
            )
            fiscal_doc_lines = set(move.fiscal_document_id.fiscal_line_ids)
            if move_fiscal_lines == fiscal_doc_lines:
                raise UserError(self.env._("No new Fiscal Document Line to import!"))

            self.import_fiscal_document(move.fiscal_document_id, move_id=move.id)

    def _product_lines_amount(self, lines):
        return sum((line.quantity or 0.0) * (line.price_unit or 0.0) for line in lines)

    def _imported_line_ref(self, line):
        """Order reference and item stored on a bill line or a fiscal line."""
        order = ""
        item = ""
        if "partner_order" in line._fields:
            order = (line.partner_order or "").strip()
            item = (line.partner_order_line or "").strip()
        return order, item

    def _same_imported_item(self, left, right):
        left = (left or "").strip()
        right = (right or "").strip()
        if not left or not right:
            return False
        if left == right:
            return True
        if left.isdigit() and right.isdigit():
            return int(left) == int(right)
        return False

    def _pair_imported_lines(self, bill_lines, fiscal_lines, predicate):
        """Pair each remaining bill line with at most one fiscal line."""
        matches = []
        used_bill = self.env["account.move.line"]
        used_fiscal = self.env["l10n_br_fiscal.document.line"]
        for bill_line in bill_lines:
            candidates = fiscal_lines.filtered(
                lambda fiscal, bill_line=bill_line: predicate(bill_line, fiscal)
            )
            if len(candidates) != 1:
                continue
            fiscal_line = candidates[0]
            same_bill = bill_lines.filtered(
                lambda line, fiscal_line=fiscal_line: predicate(line, fiscal_line)
            )
            if len(same_bill) != 1:
                continue
            matches.append((bill_line, fiscal_line))
            used_bill |= bill_line
            used_fiscal |= fiscal_line
        return matches, used_bill, used_fiscal

    def _match_imported_fiscal_lines(self, fiscal_document):
        """Pair draft bill lines with the official fiscal lines.

        One line on each side is a pair when the products are compatible.
        Otherwise the order reference, then a product unique on both sides,
        then remaining lines of the same product. A leftover line of another
        product is not paired, so it cannot keep the account, the analytic
        distribution or the purchase link of the previous item. Other modules
        can keep extra bill lines that the note still covers, such as a
        service split.
        """
        self.ensure_one()
        bill_lines = self._importable_invoice_lines()
        fiscal_lines = fiscal_document.fiscal_line_ids
        if (
            len(bill_lines) == 1
            and len(fiscal_lines) == 1
            and self._imported_products_compatible(bill_lines, fiscal_lines)
        ):
            return (
                [(bill_lines, fiscal_lines)],
                self.env["account.move.line"],
                self.env["l10n_br_fiscal.document.line"],
            )

        def referenced(bill_line, fiscal_line):
            bill_order, bill_item = self._imported_line_ref(bill_line)
            fiscal_order, fiscal_item = self._imported_line_ref(fiscal_line)
            return (
                bill_order
                and fiscal_order
                and bill_order == fiscal_order
                and self._same_imported_item(bill_item, fiscal_item)
            )

        matches, used_bill, used_fiscal = self._pair_imported_lines(
            bill_lines, fiscal_lines, referenced
        )
        remaining_bill = bill_lines - used_bill
        remaining_fiscal = fiscal_lines - used_fiscal

        def same_product(bill_line, fiscal_line):
            return (
                bill_line.product_id and bill_line.product_id == fiscal_line.product_id
            )

        product_matches, product_bill, product_fiscal = self._pair_imported_lines(
            remaining_bill, remaining_fiscal, same_product
        )
        matches.extend(product_matches)
        remaining_bill -= product_bill
        remaining_fiscal -= product_fiscal
        remaining_bill = remaining_bill.sorted(
            key=lambda line: (line.sequence, line.id)
        )
        remaining_fiscal = remaining_fiscal.sorted(key=lambda line: line.id)
        used_fiscal = self.env["l10n_br_fiscal.document.line"]
        paired_bill = self.env["account.move.line"]
        for bill_line in remaining_bill:
            candidates = (remaining_fiscal - used_fiscal).filtered(
                lambda fiscal_line, product=bill_line.product_id: product
                and fiscal_line.product_id == product
            )
            if not candidates:
                continue
            fiscal_line = candidates[0]
            matches.append((bill_line, fiscal_line))
            used_fiscal |= fiscal_line
            paired_bill |= bill_line
        remaining_bill -= paired_bill
        remaining_fiscal -= used_fiscal
        return matches, remaining_bill, remaining_fiscal

    def _imported_products_compatible(self, bill_line, fiscal_line):
        """True when a one-line pair can keep the bill line.

        A missing product on either side still pairs: the XML, or the
        purchase order, supplies the product afterwards. Two different
        products do not pair.
        """
        return (
            not bill_line.product_id
            or not fiscal_line.product_id
            or bill_line.product_id == fiscal_line.product_id
        )

    def _imported_bill_line_snapshot(self, line):
        """Accounting data the XML does not carry."""
        snapshot = {
            "account_id": line.account_id.id,
            "name": line.name,
            "price_unit": line.price_unit,
        }
        if "analytic_distribution" in line._fields:
            snapshot["analytic_distribution"] = line.analytic_distribution
        if "purchase_line_id" in line._fields and line.purchase_line_id:
            snapshot["purchase_line_id"] = line.purchase_line_id.id
        return snapshot

    def _restore_imported_bill_line(self, line, snapshot, fiscal_line):
        """Put back the account, the analytic plan and the purchase link."""
        restore = {}
        if snapshot.get("account_id") and line.account_id.id != snapshot["account_id"]:
            restore["account_id"] = snapshot["account_id"]
        if snapshot.get("analytic_distribution"):
            restore["analytic_distribution"] = snapshot["analytic_distribution"]
        if snapshot.get("purchase_line_id") and "purchase_line_id" in line._fields:
            restore["purchase_line_id"] = snapshot["purchase_line_id"]
        if restore:
            line.with_context(check_move_validity=False).write(restore)
        values = {}
        name = fiscal_line.name or snapshot.get("name")
        if name and line.name != name:
            values["name"] = name
        price = fiscal_line.price_unit
        if price and line.price_unit != price:
            values["price_unit"] = price
        if values:
            line.with_context(check_move_validity=False).write(values)

    def _imported_fiscal_tax_amounts(self, fiscal_line):
        """Tax amounts included and excluded from the XML unit price."""
        amt_inc = (
            (fiscal_line.icms_value or 0.0)
            + (fiscal_line.pis_value or 0.0)
            + (fiscal_line.cofins_value or 0.0)
            + (fiscal_line.issqn_value or 0.0)
            + (fiscal_line.icmsfcp_value or 0.0)
            + (fiscal_line.ibs_value or 0.0)
            + (fiscal_line.cbs_value or 0.0)
        )
        amt_not_inc = (
            (fiscal_line.icmsst_value or 0.0)
            + (fiscal_line.ipi_value or 0.0)
            + (fiscal_line.ii_value or 0.0)
            + (fiscal_line.icmsfcpst_value or 0.0)
        )
        return amt_inc, amt_not_inc

    def _write_imported_fiscal_line(self, bill_line, fiscal_line, fiscal_document):
        """Write the official fiscal line onto an existing bill line."""
        amt_inc, amt_not_inc = self._imported_fiscal_tax_amounts(fiscal_line)
        fiscal_line.write(
            {
                "amount_tax_included": amt_inc,
                "amount_tax_not_included": amt_not_inc,
            }
        )
        values = {
            "product_id": fiscal_line.product_id.id,
            "quantity": fiscal_line.quantity,
            "name": fiscal_line.name,
            "price_unit": fiscal_line.price_unit,
            "fiscal_document_line_id": fiscal_line.id,
            "cfop_id": fiscal_line.cfop_id.id,
            "fiscal_operation_id": (
                fiscal_line.fiscal_operation_id.id
                or fiscal_document.fiscal_operation_id.id
            ),
        }
        uom = fiscal_line.uot_id or fiscal_line.uom_id
        if uom:
            values["product_uom_id"] = uom.id
        bill_line.with_context(check_move_validity=False).write(values)

    def _create_imported_bill_line(self, fiscal_line, fiscal_document):
        """Create the bill line of a fiscal line that had no pair."""
        values = {
            "move_id": self.id,
            "display_type": "product",
            "product_id": fiscal_line.product_id.id,
            "name": fiscal_line.name or fiscal_line.product_id.display_name,
            "quantity": fiscal_line.quantity,
            "price_unit": fiscal_line.price_unit,
            "fiscal_document_line_id": fiscal_line.id,
        }
        uom = fiscal_line.uot_id or fiscal_line.uom_id
        if uom:
            values["product_uom_id"] = uom.id
        return (
            self.env["account.move.line"]
            .with_context(check_move_validity=False)
            .create(values)
        )

    def _apply_imported_fiscal_header(self, fiscal_document):
        """Copy the official document identity onto this draft bill."""
        from odoo.tests import Form

        move_form = Form(
            self.with_context(
                default_move_type=self.move_type,
                account_predictive_bills_disable_prediction=True,
                force_fiscal_amount_recompute=True,
                check_move_validity=False,
            )
        )
        move_form.partner_id = fiscal_document.partner_id
        move_form.invoice_date = fiscal_document.document_date
        move_form.document_type_id = fiscal_document.document_type_id
        move_form.fiscal_document_id = fiscal_document
        move_form.fiscal_operation_id = fiscal_document.fiscal_operation_id
        for field_name, value in (
            ("date", fiscal_document.document_date),
            ("document_serie", fiscal_document.document_serie),
        ):
            if not move_form._get_modifier(field_name, "invisible"):
                setattr(move_form, field_name, value)
        if not move_form._get_modifier("document_serie_id", "invisible"):
            move_form.document_serie_id = fiscal_document._import_document_serie()
        if (
            "l10n_latam.document.type" in self.env
            and move_form.l10n_latam_use_documents
        ):
            latam_doc_type = self._find_latam_document_type(
                fiscal_document.document_type_id, fiscal_document.company_id
            )
            if latam_doc_type:
                move_form.l10n_latam_document_type_id = latam_doc_type
            if move_form.l10n_latam_manual_document_number:
                move_form.l10n_latam_document_number = fiscal_document.document_number
        move_form.save()

    def _unlink_empty_previous_fiscal_document(self, previous, fiscal_document):
        if (
            previous
            and previous != fiscal_document
            and previous.exists()
            and not previous.move_ids
        ):
            previous.sudo().unlink()

    def _offer_imported_bill_matching(self):
        automation = getattr(self, "_auto_match_on_bill_import", None)
        if (
            automation
            and self.state == "draft"
            and not getattr(self, "need_validation", False)
        ):
            automation()

    def _apply_imported_fiscal_document(
        self, fiscal_document, confirm_divergence=False
    ):
        """Write the official document onto this draft bill.

        A difference above 0.01 between the shell total and the XML total
        requires ``confirm_divergence``. A draft with no product lines has
        nothing to compare, so it is completed without that confirmation.
        Matched product lines stay and receive the XML quantity, price,
        description and taxes. A bill line with no pair is removed. A
        fiscal line with no pair becomes a new bill line. An empty draft
        still uses ``import_fiscal_document``, the same path as a new
        vendor bill, so the taxes match the XML.
        """
        self.ensure_one()
        if self.state != "draft":
            raise UserError(self.env._("Cannot import in non draft Account Move!"))
        already_applied = (
            self._fiscal_lines_already_applied()
            and self.fiscal_document_id == fiscal_document
        )
        if already_applied:
            raise UserError(
                self.env._(
                    "The imported fiscal document is already applied to this bill."
                )
            )
        previous = self.fiscal_document_id
        if previous and previous.imported_document and previous != fiscal_document:
            raise UserError(
                self.env._(
                    "Vendor bill %(bill)s is already linked to another imported "
                    "fiscal document and cannot be replaced.",
                    bill=self.display_name,
                )
            )
        other_bill = fiscal_document.move_ids.filtered(
            lambda move: move != self
            and move.state != "cancel"
            and move.move_type in ("in_invoice", "in_refund")
        )[:1]
        if other_bill:
            raise UserError(
                self.env._(
                    "This fiscal document is already linked to vendor bill "
                    "%(bill)s and cannot be applied to %(target)s.",
                    bill=other_bill.display_name,
                    target=self.display_name,
                )
            )
        bill_lines = self._importable_invoice_lines()
        bill_amount = self._product_lines_amount(bill_lines)
        xml_amount = self._product_lines_amount(fiscal_document.fiscal_line_ids)
        differs = bill_lines and (
            self.currency_id.compare_amounts(abs(bill_amount - xml_amount), 0.01) > 0
        )
        if differs and not confirm_divergence:
            raise UserError(
                self.env._(
                    "Confirm the quantity or amount difference before "
                    "applying the XML.\n"
                    "Bill total %(bill)s, XML total %(xml)s.",
                    bill=bill_amount,
                    xml=xml_amount,
                )
            )
        bill_lines = self._importable_invoice_lines()
        if not bill_lines:
            product_lines = self.invoice_line_ids
            if product_lines:
                if previous == fiscal_document:
                    # _inherits deletes the parent fiscal line together with the
                    # accounting line. Detach an already imported line first so
                    # rebuilding the bill cannot remove it from the official XML.
                    product_lines.with_context(check_move_validity=False).write(
                        {"fiscal_document_line_id": False}
                    )
                product_lines.with_context(check_move_validity=False).unlink()
            if previous and previous != fiscal_document:
                self.with_context(check_move_validity=False).write(
                    {"fiscal_document_id": False}
                )
            self.import_fiscal_document(fiscal_document, move_id=self.id)
            self._unlink_empty_previous_fiscal_document(previous, fiscal_document)
            return self

        matches, unmatched_bill, unmatched_fiscal = self._match_imported_fiscal_lines(
            fiscal_document
        )
        snapshots = {
            bill_line.id: self._imported_bill_line_snapshot(bill_line)
            for bill_line, _fiscal_line in matches
        }
        if previous == fiscal_document:
            official_lines = fiscal_document.fiscal_line_ids
            unmatched_bill.filtered(
                lambda line: line.fiscal_document_line_id in official_lines
            ).with_context(check_move_validity=False).write(
                {"fiscal_document_line_id": False}
            )
        if previous and previous != fiscal_document:
            self.with_context(check_move_validity=False).write(
                {"fiscal_document_id": False}
            )
        self._apply_imported_fiscal_header(fiscal_document)
        for bill_line, fiscal_line in matches:
            self._write_imported_fiscal_line(bill_line, fiscal_line, fiscal_document)
            self._restore_imported_bill_line(
                bill_line, snapshots[bill_line.id], fiscal_line
            )
        for fiscal_line in unmatched_fiscal:
            created = self._create_imported_bill_line(fiscal_line, fiscal_document)
            self._write_imported_fiscal_line(created, fiscal_line, fiscal_document)
        if unmatched_bill:
            unmatched_bill.with_context(check_move_validity=False).unlink()
        self._post_import_move_link(fiscal_document)
        self._propagate_match_source_analytic_distribution()
        self._offer_imported_bill_matching()
        self._unlink_empty_previous_fiscal_document(previous, fiscal_document)
        return self

    def import_fiscal_document(
        self,
        fiscal_document,
        move_id=None,
        move_type="in_invoice",
    ):
        """
        Import the data from an existing fiscal document into a new
        invoice or into an existing invoice.
        First it transfers the "shadowed" fields and fill the other
        mandatory invoice fields.
        The account.move onchanges of these fields are properly
        triggered as if the invoice was filled manually.
        Then it creates each account.move.line and fill them using
        their fiscal_document_id onchange.
        """
        if move_id:
            move = self.env["account.move"].browse(move_id)
        else:
            move = self.env["account.move"]
        from odoo.tests import Form

        move_form = Form(
            move.with_context(
                default_move_type=move_type,
                account_predictive_bills_disable_prediction=True,
                force_fiscal_amount_recompute=True,
                check_move_validity=False,
                # Prevent early unbalance crashes during saving
            )
        )

        if not move_id or not move.fiscal_document_id:
            move_form.partner_id = fiscal_document.partner_id
            move_form.invoice_date = fiscal_document.document_date
            move_form.document_type_id = fiscal_document.document_type_id
            move_form.fiscal_document_id = fiscal_document
            move_form.fiscal_operation_id = fiscal_document.fiscal_operation_id
            for field_name, value in (
                ("date", fiscal_document.document_date),
                ("document_serie", fiscal_document.document_serie),
            ):
                if not move_form._get_modifier(field_name, "invisible"):
                    setattr(move_form, field_name, value)
            if not move_form._get_modifier("document_serie_id", "invisible"):
                move_form.document_serie_id = fiscal_document._import_document_serie()
            if (
                "l10n_latam.document.type" in self.env
                and move_form.l10n_latam_use_documents
            ):
                latam_doc_type = self._find_latam_document_type(
                    fiscal_document.document_type_id, fiscal_document.company_id
                )
                if latam_doc_type:
                    move_form.l10n_latam_document_type_id = latam_doc_type
                if move_form.l10n_latam_manual_document_number:
                    move_form.l10n_latam_document_number = (
                        fiscal_document.document_number
                    )

        unit_and_prices = []
        for line in fiscal_document.fiscal_line_ids:
            with move_form.invoice_line_ids.new() as line_form:
                line_form.cfop_id = line.cfop_id
                line_form.fiscal_operation_id = (
                    line.fiscal_operation_id or fiscal_document.fiscal_operation_id
                )
                line_form.product_id = line.product_id
                line_form.quantity = line.quantity
                line_form.fiscal_document_line_id = line

                # SEFAZ Standard: What is included in vProd?
                # IBS/CBS are "por dentro" (tax_group tax_include=True) like
                # ICMS/PIS/COFINS, so they belong to amt_inc, not amt_not_inc.
                amt_inc = (
                    (line.icms_value or 0.0)
                    + (line.pis_value or 0.0)
                    + (line.cofins_value or 0.0)
                    + (line.issqn_value or 0.0)
                    + (line.icmsfcp_value or 0.0)
                    + (line.ibs_value or 0.0)
                    + (line.cbs_value or 0.0)
                )
                amt_not_inc = (
                    (line.icmsst_value or 0.0)
                    + (line.ipi_value or 0.0)
                    + (line.ii_value or 0.0)
                    + (line.icmsfcpst_value or 0.0)
                )

                unit_and_prices.append(
                    {
                        "uot_id": line.uot_id.id if line.uot_id else False,
                        "price_unit": line.price_unit,
                        "fiscal_line_id": line.id,
                        "amt_inc": amt_inc,
                        "amt_not_inc": amt_not_inc,
                    }
                )

        move_form.save()
        move = self.env["account.move"].browse(move_form.id)

        invoice_line_write_vals = []
        dummy_lines_to_unlink = self.env["l10n_br_fiscal.document.line"]

        for index, item in enumerate(unit_and_prices):
            if index < len(move.invoice_line_ids):
                aml = move.invoice_line_ids[index]
                dummy_fiscal_line = aml.fiscal_document_line_id

                if dummy_fiscal_line and dummy_fiscal_line.id != item["fiscal_line_id"]:
                    dummy_lines_to_unlink |= dummy_fiscal_line

                # Pre-populate exact tax values into the fiscal line
                # directly to bypass Form stripping
                self.env["l10n_br_fiscal.document.line"].browse(
                    item["fiscal_line_id"]
                ).write(
                    {
                        "amount_tax_included": item["amt_inc"],
                        "amount_tax_not_included": item["amt_not_inc"],
                    }
                )

                # amount_tax_(not_)included are NOT repeated here: they are
                # delegated to the fiscal line through _inherits and writing
                # them along with a new fiscal_document_line_id in the same
                # vals would be ambiguous (old or new parent record?).
                invoice_line_write_vals.append(
                    (
                        1,
                        aml.id,
                        {
                            "product_uom_id": item["uot_id"],
                            "price_unit": item["price_unit"],
                            "fiscal_document_line_id": item["fiscal_line_id"],
                        },
                    )
                )

        # Write safely bypassing strict validity checks mid-loop
        move.with_context(check_move_validity=False).write(
            {"invoice_line_ids": invoice_line_write_vals}
        )

        if dummy_lines_to_unlink:
            dummy_lines_to_unlink.unlink()

        # Persistent extension point of the import path: modules that know the
        # source documents (e.g. l10n_br_purchase linking the bill lines to
        # their purchase order lines) attach to it here. The enrichments below
        # run after them, on purpose: they read what the link phase resolved.
        move._post_import_move_link(fiscal_document)

        # The analytic plan of the order the document comes from is not part
        # of the supplier XML: it is carried over from the matched source
        # before the bill is handed over to the receipt matching.
        move._propagate_match_source_analytic_distribution()

        # Loose coupling with stock_picking_bill_matching (OCA
        # stock-logistics-workflow), which is NOT a dependency: the imported
        # bill is offered to its import-time automation, which matches it
        # against the receipts carrying the same line reference (in Brazil the
        # reference derived from the purchase order line) when the company asks
        # for it. The entry point does not exist when the module is absent.
        # Only a bill that can still be written is offered, and never at the
        # price of a failed import: this is a convenience.
        automation = getattr(move, "_auto_match_on_bill_import", None)
        if (
            automation
            and move.state == "draft"
            and not getattr(move, "need_validation", False)
        ):
            automation()

        return move_form

    def _post_import_move_link(self, fiscal_document):
        """Link the imported move to other documents after building its lines.

        This persistent extension point is shared by the interactive wizard,
        DF-e actions and batch imports. Modules that know the source documents
        can implement the link without depending on a transient wizard.

        Order of the import path: this link phase runs first; the enrichments
        of this module (analytic plan, receipt matching) follow it, so they
        see the links it wrote. A hook that freezes the record — a review or
        tier validation request, typically — must be called after these
        enrichments, or their writes land on a read-only record.
        """

    def _propagate_match_source_analytic_distribution(self):
        """Carry the analytic distribution of the matched source onto the
        imported bill lines.

        A purchase order line may be planned analytically (a cost centre, a
        project); the supplier XML of course knows nothing about it. When the
        import matched the document line against such a source, the bill line
        keeps the analytic plan the buyer set on the order.

        The source is read in two steps, the cheap one first:
        - the line the link phase already resolved (``purchase_line_id``, set
          by l10n_br_purchase or l10n_br_purchase_dfe) is the exact record;
        - otherwise the canonical (partner order, item position) reference of
          the bill line is enough to find it again through the match candidate
          view of l10n_br_fiscal_edi_import_match, which this module asks the
          environment for: no dependency, and no-op when that module is not
          installed. That view is itself the only place knowing about purchase
          order lines, and it degrades to nothing when purchase is absent.
        So this module depends on neither purchase nor analytic: it copies
        data, it does not model the relation.

        Only the lines still without a distribution are touched: an operator
        who already planned a line keeps his choice.
        """
        if getattr(self, "need_validation", False):
            # a review froze the bill: an enrichment write here would be
            # refused, and the reviewer sees the lines anyway
            return
        lines = self.invoice_line_ids.filtered(
            lambda line: line.display_type == "product"
            and not line.analytic_distribution
        )
        if not lines:
            return
        candidate_model = self.env.get("l10n_br_fiscal.document.import.match.candidate")
        view_flushed = False
        for line in lines:
            source = (
                line.purchase_line_id if "purchase_line_id" in line._fields else None
            )
            if source:
                if source.analytic_distribution:
                    line.analytic_distribution = source.analytic_distribution
                continue
            if candidate_model is None or not (
                line.partner_order and line.partner_order_line
            ):
                continue
            try:
                position = int(line.partner_order_line)
            except (TypeError, ValueError):
                # the reference the supplier declared is not an item number
                continue
            if not view_flushed:
                # the candidates are a SQL view: it cannot see what this
                # transaction only has in the ORM cache yet
                self.env.flush_all()
                view_flushed = True
            candidates = candidate_model.with_company(self.company_id).search(
                [
                    ("partner_id", "=", self.partner_id.id),
                    ("company_id", "=", self.company_id.id),
                    ("po_ref", "=", line.partner_order.strip()),
                    ("po_line_no", "=", position),
                ]
            )
            for candidate in candidates:
                if candidate.analytic_distribution:
                    line.analytic_distribution = candidate.analytic_distribution
                    break

    def _l10n_br_import_bill_label(self):
        """Identify a draft vendor bill in the XML import wizard.

        A draft without a journal number is shown as Draft Bill, which
        does not tell one candidate from another. The purchase origin,
        fiscal number, supplier and amount do.
        """
        self.ensure_one()
        parts = []
        if self.invoice_origin:
            parts.append(self.invoice_origin)
        if self.document_number:
            if self.document_serie:
                parts.append(f"{self.document_serie}/{self.document_number}")
            else:
                parts.append(self.document_number)
        if self.partner_id:
            parts.append(self.partner_id.display_name)
        if self.currency_id:
            parts.append(self.currency_id.format(self.amount_total))
        return " · ".join(parts) or self._get_move_display_name()

    @api.depends(
        "partner_id",
        "date",
        "state",
        "move_type",
        "invoice_origin",
        "document_serie",
        "document_number",
        "amount_total",
        "currency_id",
    )
    @api.depends_context("input_full_display_name", "l10n_br_import_bill_label")
    def _compute_display_name(self):
        if not self.env.context.get("l10n_br_import_bill_label"):
            return super()._compute_display_name()
        for move in self:
            move.display_name = move._l10n_br_import_bill_label()

    @api.model
    def name_search(self, name="", args=None, operator="ilike", limit=100):
        """Search candidate bills by origin, supplier, number or reference."""
        if not self.env.context.get("l10n_br_import_bill_label") or not name:
            return super().name_search(
                name=name, args=args, operator=operator, limit=limit
            )
        domain = [
            "|",
            "|",
            "|",
            ("invoice_origin", operator, name),
            ("partner_id", operator, name),
            ("document_number", operator, name),
            ("ref", operator, name),
        ]
        moves = self.search((args or []) + domain, limit=limit)
        return [(move.id, move.display_name) for move in moves]
