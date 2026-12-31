# Copyright 2020 KMEE INFORMATICA LTDA
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl).

import logging
from collections import OrderedDict

from markupsafe import Markup

from odoo import _, api, fields, models
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)


class ContractContract(models.Model):
    _name = "contract.contract"
    _inherit = [_name, "l10n_br_fiscal.document.mixin"]

    currency_id = fields.Many2one(
        readonly=False,
    )
    country_id = fields.Many2one(
        related="company_id.country_id", store=True, precompute=True
    )

    contract_recalculate_taxes_before_invoice = fields.Boolean(
        string="Recalculate Fiscal Operation Line Before Invoicing",
        default=True,
    )

    @api.model
    def _fiscal_operation_domain(self):
        domain = [("state", "=", "approved")]
        return domain

    @api.model
    def default_get(self, fields_list):
        vals = super().default_get(fields_list)
        contract_type = vals.get("contract_type")
        if contract_type:
            company_id = vals.get("company_id")
            if company_id:
                company_id = self.env["res.company"].browse(company_id)
            else:
                company_id = self.env.company
            if contract_type == "sale":
                fiscal_operation_id = company_id.contract_sale_fiscal_operation_id
            else:
                fiscal_operation_id = company_id.contract_purchase_fiscal_operation_id
            vals.update(
                {
                    "fiscal_operation_id": fiscal_operation_id.id,
                }
            )
        return vals

    cnpj_cpf = fields.Char(
        string="CNPJ/CPF",
        related="partner_id.vat",
    )

    legal_name = fields.Char(
        string="Legal Name",
        related="partner_id.legal_name",
    )

    ie = fields.Char(
        string="State Tax Number/RG",
        related="partner_id.l10n_br_ie_code",
    )

    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        string="Fiscal Operation",
        domain=lambda self: self._fiscal_operation_domain(),
    )

    comment_ids = fields.Many2many(
        comodel_name="l10n_br_fiscal.comment",
        relation="contract_comment_rel",
        column1="contract_id",
        column2="comment_id",
        string="Comments",
    )

    operation_name = fields.Char(
        copy=False,
    )

    @api.model
    def _get_fiscal_lines_field_name(self):
        return "contract_line_ids"

    @api.model
    def _get_view_cache_key(self, view_id=None, view_type="form", **options):
        """Fiscal fields are injected only for Brazilian companies."""
        key = super()._get_view_cache_key(view_id, view_type, **options)
        return key + (self.env.company.country_id.code == "BR",)

    @api.model
    def _get_view(self, view_id=None, view_type="form", **options):
        arch, view = super()._get_view(view_id, view_type, **options)
        if view_type == "form" and self.env.company.country_id.code == "BR":
            arch = self.env["contract.line"].inject_fiscal_fields(arch)
        return arch, view

    def _prepare_invoice(self, date_invoice, journal=None):
        self.ensure_one()
        invoice_vals = super()._prepare_invoice(date_invoice, journal)
        invoice_vals.update(self._prepare_br_fiscal_dict())
        if self.manual_customer_additional_data:
            invoice_vals["manual_customer_additional_data"] = (
                self.manual_customer_additional_data
            )
        return invoice_vals

    def write(self, vals):
        """Fill in the lines that existed before the fiscal operation."""
        if vals.get("fiscal_operation_id"):
            self.contract_line_ids.filtered(
                lambda line: not line.display_type and not line.fiscal_operation_id
            ).write({"fiscal_operation_id": vals["fiscal_operation_id"]})
        return super().write(vals)

    @api.constrains("fiscal_operation_id", "contract_line_ids")
    def _check_fiscal_operation_line(self):
        self.contract_line_ids._check_fiscal_operation_line()

    def _get_lines_missing_fiscal_operation(self, date_ref):
        """Lines to invoice on the date that would block the invoicing."""
        self.ensure_one()
        if not self.fiscal_operation_id:
            return self.env["contract.line"]
        lines = self._get_lines_to_invoice(date_ref)
        if self.contract_recalculate_taxes_before_invoice:
            lines._compute_fiscal_operation_line_id()
        return lines._filter_missing_fiscal_operation()

    def _schedule_missing_fiscal_operation(self, lines):
        """Tell the responsible once, as the cron finds the contract every day."""
        self.ensure_one()
        user = self.user_id or self.env.user
        self = self.with_context(lang=user.lang)
        activity_type = self.env.ref("mail.mail_activity_data_warning")
        summary = _("Contract not invoiced: fiscal operation missing")
        if self.activity_ids.filtered(
            lambda activity: activity.activity_type_id == activity_type
            and activity.summary == summary
        ):
            return
        self.activity_schedule(
            "mail.mail_activity_data_warning",
            summary=summary,
            note=lines.with_env(self.env)._get_missing_fiscal_operation_message(),
            user_id=user.id,
        )

    @api.model
    def _cron_recurring_create(self, date_ref=False, create_type="invoice"):
        self = self.with_context(skip_missing_fiscal_operation=True)
        return super()._cron_recurring_create(date_ref, create_type=create_type)

    def _recurring_create_invoice(self, date_ref=False):
        if date_ref and self.env.context.get("skip_missing_fiscal_operation"):
            # a contract that cannot be invoiced must not block the other ones
            for contract in self:
                lines = contract._get_lines_missing_fiscal_operation(date_ref)
                if lines:
                    contract._schedule_missing_fiscal_operation(lines)
                    self -= contract
        moves = super()._recurring_create_invoice(date_ref)

        for move in moves:
            move.fiscal_document_id._compute_document_serie_id()

        return moves

    def _add_contract_origin(self, invoices):
        # Workaround: when many modules that extend contract.contract are
        # installed together with --test-enable, this module's own test can
        # run while the registry is mid-way through incorporating another
        # module's extension of the model (e.g. contract_payment_mode,
        # loaded later in the same batch). That leaves `display_name`'s
        # compute temporarily unregistered, raising a KeyError here. This
        # only posts an informational chatter message, so skip it instead
        # of failing invoice creation.
        # TODO remove once this is fixed upstream in the `contract` module.
        try:
            return super()._add_contract_origin(invoices)
        except KeyError:
            _logger.info(
                "Skipping contract origin chatter message for %s due to a "
                "known registry timing issue in the `contract` module.",
                self,
            )

    def _message_post_safe(self, **kwargs):
        # Workaround: see _add_contract_origin() above for why this can
        # raise a KeyError. The message is informational, so skip it.
        # TODO remove once this is fixed upstream in the `contract` module.
        try:
            return self.message_post(**kwargs)
        except KeyError:
            _logger.info(
                "Skipping chatter message for %s due to a known registry "
                "timing issue in the `contract` module.",
                self,
            )

    def recurring_create_invoice(self):
        self.ensure_one()
        invoices = self._recurring_create_invoice()
        for invoice in invoices:
            body = Markup(
                self.env._("Contract manually invoiced: %(invoice_link)s")
            ) % {"invoice_link": invoice._get_html_link(title=invoice.name)}
            self._message_post_safe(body=body)
        return invoices

    def _prepare_recurring_invoices_values(self, date_ref=False):
        """
        Overwrite contract method to verify and create invoices according to
        the Fiscal Operation of each contract line
        :return: list of dictionaries (inv_ids)
        """
        non_fiscal = self.filtered(lambda contract: not contract.fiscal_operation_id)
        if non_fiscal and non_fiscal != self:
            fiscal = self - non_fiscal
            return fiscal._prepare_recurring_invoices_values(
                date_ref=date_ref
            ) + non_fiscal._prepare_recurring_invoices_values(date_ref=date_ref)

        super_inv_vals = super()._prepare_recurring_invoices_values(date_ref=date_ref)
        # TODO adapt for multi-countries

        if not self.fiscal_operation_id:
            if isinstance(super_inv_vals, list):
                for inv_val in super_inv_vals:
                    inv_val["document_type_id"] = False
            else:
                super_inv_vals["document_type_id"] = False
            return super_inv_vals

        if not isinstance(super_inv_vals, list):
            super_inv_vals = [super_inv_vals]

        groups = OrderedDict()

        for invoice_val in super_inv_vals:
            base_header = {
                k: v for k, v in invoice_val.items() if k != "invoice_line_ids"
            }

            for inv_line in invoice_val.get("invoice_line_ids", []):
                if not isinstance(inv_line, list | tuple) or len(inv_line) < 3:
                    continue
                line_vals = inv_line[2] or {}

                contract_line_id = self.env["contract.line"].browse(
                    line_vals.get("contract_line_id")
                )
                # section and note lines only: the next date was already moved
                if (
                    contract_line_id
                    and contract_line_id.display_type
                    and not contract_line_id.create_invoice_visibility
                ):
                    continue

                operation_line_id = self.env["l10n_br_fiscal.operation.line"].browse(
                    line_vals.get("fiscal_operation_line_id")
                )
                if not operation_line_id:
                    raise UserError(
                        contract_line_id._get_missing_fiscal_operation_message()
                    )

                fiscal_document_type = operation_line_id.get_document_type(
                    self.company_id
                )
                doc_type_id = fiscal_document_type.id

                # one invoice per fiscal document key
                split_key = (
                    contract_line_id._get_document_split_key(fiscal_document_type)
                    if contract_line_id
                    else (doc_type_id,)
                )
                key = (invoice_val.get("partner_id"),) + split_key

                if key not in groups:
                    inv_to_append = base_header.copy()
                    inv_to_append.update(
                        {
                            "invoice_line_ids": [],
                            "document_type_id": doc_type_id,
                            "document_serie_id": self.env[
                                "l10n_br_fiscal.document.serie"
                            ]
                            .search(
                                [
                                    ("document_type_id", "=", doc_type_id),
                                    ("company_id", "=", self.company_id.id),
                                ],
                                limit=1,
                            )
                            .id,
                        }
                    )
                    groups[key] = inv_to_append

                groups[key]["invoice_line_ids"].append(inv_line)

        return list(groups.values())
