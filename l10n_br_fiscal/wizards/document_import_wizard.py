# Copyright (C) 2023  Felipe Zago Rodrigues - Kmee
# License AGPL-3 - See http://www.gnu.org/licenses/agpl-3.0.html

import base64
import logging

from erpbrasil.base.fiscal.cnpj_cpf import validar_cnpj, validar_cpf
from erpbrasil.base.fiscal.edoc import detectar_chave_edoc
from erpbrasil.base.misc import punctuation_rm

from odoo import _, api, fields, models
from odoo.exceptions import UserError

from ..constants.fiscal import (
    FISCAL_IN,
    FISCAL_IN_OUT,
    FISCAL_OUT,
)

_logger = logging.getLogger(__name__)

try:
    from xsdata.exceptions import ParserError
    from xsdata.formats.dataclass.parsers import XmlParser
except ImportError:
    _logger.error(_("xsdata Python lib not installed!"))


class DocumentImportWizard(models.TransientModel):
    _name = "l10n_br_fiscal.document.import.wizard"
    _description = "Import Document Wizard"
    _inherit = "l10n_br_fiscal.base.wizard.mixin"

    company_id = fields.Many2one(
        comodel_name="res.company",
        string="Company",
        default=lambda self: self.env.company.id,
    )

    file = fields.Binary(string="File to Import")

    file_name = fields.Char()

    allow_product_creation = fields.Boolean(
        string="Create unmapped products",
        default=False,
        help="If enabled, products that don't match an existing record will be"
        " automatically created during import. If disabled (default), the"
        " import will raise an error when an unmapped product is found so you"
        " can map it in the product lines above before importing.",
    )

    date_in_out = fields.Datetime(
        default=fields.Datetime.now,
        help="Effective incoming/outgoing date of the goods (DT_E_S in the "
        "SPED bookkeeping). Defaults to today; adjust it when the physical "
        "receipt happened on another date.",
    )

    imported_products_ids = fields.One2many(
        string="Imported Products",
        comodel_name="l10n_br_fiscal.document.import.wizard.line",
        inverse_name="import_xml_id",
    )

    fiscal_operation_id = fields.Many2one(
        comodel_name="l10n_br_fiscal.operation",
        string="Fiscal Operation",
        domain="[('fiscal_operation_type', '=', fiscal_operation_type)]",
    )

    document_type = fields.Char()

    currency_id = fields.Many2one(related="company_id.currency_id")

    amount_total = fields.Monetary(
        string="Document Total",
    )

    fiscal_operation_type = fields.Selection(
        selection=FISCAL_IN_OUT,
        compute="_compute_fiscal_operation_type",
    )

    issuer_cnpj = fields.Char(string="Issuer CNPJ")
    issuer_legal_name = fields.Char()
    issuer_name = fields.Char(string="Fantasia")
    issuer_partner_id = fields.Many2one(
        comodel_name="res.partner",
    )
    issuer_type_in_out = fields.Selection(selection=FISCAL_IN_OUT, string="Issuer Type")

    destination_cnpj = fields.Char(string="Destination CNPJ")
    destination_name = fields.Char()
    destination_partner_id = fields.Many2one(
        comodel_name="res.partner",
    )
    destination_type_in_out = fields.Selection(
        selection=FISCAL_IN_OUT, string="Destination Type"
    )

    @api.depends("issuer_cnpj", "company_id.cnpj_cpf")
    def _compute_fiscal_operation_type(self):
        # The issuer CNPJ comes formatted from the access key, while the
        # company document (cnpj_cpf is the raw vat) may be stored with or
        # without punctuation.
        for wizard in self:
            issuer = punctuation_rm(wizard.issuer_cnpj or "")
            company = punctuation_rm(wizard.company_id.cnpj_cpf or "")
            wizard.fiscal_operation_type = "out" if issuer == company else "in"

    def _search_partner(self, cnpj=None, name=None, legal_name=None):
        """
        Search for a partner based on CNPJ, name, or legal name.

        This method searches for a partner in the `res.partner` model
        based on the provided CNPJ, name, or legal name.
        If a CNPJ is provided, it validates whether it is a
        company or an individual and constructs the search domain accordingly.

        If a legal name or name is provided, it constructs the
        search domain to match either the legal name or the name.
        If neither CNPJ nor legal name/name is provided, it raises a UserError.

        Args:
            cnpj (str, optional): The CNPJ or CPF of the partner.
            name (str, optional): The name of the partner.
            legal_name (str, optional): The legal name of the partner.

        Returns:
            recordset: A recordset of the found partner, limited to one result.

        Raises:
            UserError: If neither CNPJ nor legal name/name is provided.
        """
        if cnpj:
            if validar_cnpj(cnpj):
                domain = [("is_company", "=", True)]
            elif validar_cpf(cnpj):
                domain = [("is_company", "=", False)]
            domain.append(("cnpj_cpf_stripped", "=", punctuation_rm(cnpj)))
        elif legal_name or name:
            domain = [("is_company", "=", True)]
            domain += [
                "|",
                ("legal_name", "ilike", legal_name or name),
                ("name", "ilike", name or legal_name),
            ]
        else:
            raise UserError(_("No CNPJ or Legal Name to search for a partner!"))
        return self.env["res.partner"].search(domain, limit=1)

    def _company_from_destination_cnpj(self):
        """Company of the document, found through the CNPJ of the recipient.

        In a multi-company database the CNPJ of the destination (us, on an
        inbound document) identifies which of our companies the document
        belongs to. Every company allowed to the user is considered, not only
        the ones currently active in the company switcher: a document
        addressed to another allowed company must not be imported silently in
        the active one. An ambiguous CNPJ (several companies sharing it) or a
        company the user has no access to stops the import explicitly.
        """
        cnpj = punctuation_rm(self.destination_cnpj or "")
        if not cnpj:
            return self.env["res.company"]
        companies = (
            self.env["res.company"]
            .sudo()
            .search([])
            .filtered(lambda company: punctuation_rm(company.cnpj_cpf or "") == cnpj)
        )
        if not companies:
            # not one of our companies (an outbound document, typically):
            # keep the current company, as before
            return self.env["res.company"]
        if len(companies) > 1:
            raise UserError(
                _(
                    "More than one company carries the CNPJ %(cnpj)s of the "
                    "document recipient: %(companies)s. Fix the company CNPJs "
                    "before importing this document.",
                    cnpj=self.destination_cnpj,
                    companies=", ".join(companies.mapped("name")),
                )
            )
        company = companies
        if not self.env.su and company not in self.env.user.company_ids:
            raise UserError(
                _(
                    "The document is addressed to company %(company)s, which "
                    "is not allowed for your user. Ask an administrator for "
                    "access to that company before importing it.",
                    company=company.name,
                )
            )
        return company

    def _select_company_from_destination(self):
        """Import the document in the company it is addressed to.

        Importing it in the user's current company instead would resolve the
        fiscal operations, the taxes and the accounting entries with another
        company's configuration: the taxes of the lines are then not found and
        the imported bill is wrong (or unimportable).

        Returns the company found through the CNPJ, empty when the document is
        addressed to nobody we know (the wizard keeps its current company).
        """
        company = self._company_from_destination_cnpj()
        if company and company != self.company_id:
            self.company_id = company
        return company

    def _import_edoc(self):
        self._select_company_from_destination()
        # the whole import runs in the company of the document: the fiscal
        # document, its operations and its taxes, and the account move that
        # l10n_br_account builds from it
        self = self.with_company(self.company_id)
        self._find_existing_document()
        if not self.document_id:
            binding, self.document_id = self._create_edoc_from_file()
        else:
            binding = self._parse_file()
        if self.date_in_out and not self.document_id.date_in_out:
            self.document_id.date_in_out = self.date_in_out
        return binding, self.document_id

    def action_import_and_open_document(self):  # TODO used?
        self._import_edoc()
        return self.action_open_document()

    def _destination_partner_from_binding(self, binding):
        pass

    def _create_edoc_from_file(self):
        pass  # meant to be overriden

    def _detect_document_type(self, code):
        self.document_type_id = self.env["l10n_br_fiscal.document.type"].search(
            [("code", "=", code)],
            limit=1,
        )

    def _find_existing_document(self):
        self.document_id = self.env["l10n_br_fiscal.document"].search(
            [
                ("document_key", "=", self.document_key.replace(" ", "")),
                ("company_id", "=", (self.company_id or self.env.company).id),
                ("imported_document", "=", True),
            ],
            limit=1,
        )

    @api.onchange("file")
    def _onchange_file(self):
        if self.file:
            self._fill_wizard_from_binding()

    def _fill_wizard_from_binding(self):
        binding = self._parse_file()
        self._detect_binding(binding)
        # The destination is read first: its CNPJ tells which company the
        # document belongs to, and the company must be known before the fiscal
        # operation, the products and the match sources are resolved in it.
        self._destination_partner_from_binding(binding)
        company = self._select_company_from_destination()
        if company:
            self = self.with_company(company)
        self._extract_binding_data(binding)
        self._find_existing_document()
        return binding

    @api.model
    def _detect_binding(self, binding):
        """
        A pluggable method were each specialized fiscal document
        importation wizard can register itself and return a tuple
        with (the_fiscal_document_type_code, the_name_of_the_importation_wizard)
        """
        raise UserError(
            _("Importation not implemented for %s!")
            % (
                type(
                    binding,
                )
            )
        )

    def action_open_document(self):
        return {
            "name": _("Document Imported"),
            "type": "ir.actions.act_window",
            "target": "current",
            "views": [[self.document_id.get_formview_id(), "form"]],
            "res_id": self.document_id.id,
            "res_model": "l10n_br_fiscal.document",
        }

    def _extract_binding_data(self, binding):
        pass  # meant to be overriden

    def _extract_key_information(self, edoc_key):
        """TODO: Melhorar códifo da chave para não precisar
        remover o tipo de chave do prefixo:
            binding.NFe.infNFe.Id[3:]
        """
        edoc = detectar_chave_edoc(edoc_key)
        self.document_key = " ".join(edoc.partes())
        self.document_number = edoc.numero_documento.strip("0")
        self.document_serie = edoc.numero_serie.strip("0")
        self.issuer_cnpj = edoc.cnpj_cpf_emitente
        self.issuer_partner_id = self._search_partner(edoc.cnpj_cpf_emitente)
        if edoc.forma_emissao == "1":
            self.issuer_type_in_out = FISCAL_OUT
            self.destination_type_in_out = FISCAL_IN
        else:
            self.issuer_type_in_out = FISCAL_IN
            self.destination_type_in_out = FISCAL_OUT

    def _find_document_type(self, code):
        return self.env["l10n_br_fiscal.document.type"].search(
            [("code", "=", code)],
            limit=1,
        )

    def _counterpart_cfop_code(self, cfop, fiscal_operation_type):
        code = str(cfop or "")
        if fiscal_operation_type != "in":
            return code
        counterpart = {"5": "1", "6": "2", "7": "3"}.get(code[:1])
        if not counterpart:
            return ""
        return counterpart + code[1:]

    def _find_fiscal_operation_line(self, cfop, nat_op, fiscal_operation_type):
        code = self._counterpart_cfop_code(cfop, fiscal_operation_type)
        if not code:
            return self.env["l10n_br_fiscal.operation.line"]
        operation_lines = self.env["l10n_br_fiscal.operation.line"].search(
            [
                ("state", "=", "approved"),
                ("fiscal_operation_type", "=", fiscal_operation_type),
                "|",
                "|",
                ("cfop_internal_id.code", "=", code),
                ("cfop_external_id.code", "=", code),
                ("cfop_export_id.code", "=", code),
            ],
        )
        for line in operation_lines:
            if line.fiscal_operation_id.name == nat_op:
                return line
        return operation_lines[:1]

    def _find_fiscal_operation(self, cfop, nat_op, fiscal_operation_type):
        """try to find a matching fiscal operation via an operation line

        ``fiscal_operation_type`` is the in/out direction of the operation
        (the related field of the operation), not its ``fiscal_type``
        (purchase, sale, return…): comparing the latter with "in"/"out" never
        matches anything.
        """
        line = self._find_fiscal_operation_line(cfop, nat_op, fiscal_operation_type)
        if line:
            return line.fiscal_operation_id

    def _match_uom_by_code(self, *codes):
        """Match a fiscal UoM from one or more XML unit codes (uCom/uTrib).

        First try the fiscal ``code`` field, then fall back to the
        ``uom_alias`` module aliases so that supplier abbreviations
        (e.g. ``MIL`` -> ``MILHEIRO``, ``UNID`` -> ``Units``) resolve to
        the company's own UoM.
        """
        codes = [code for code in codes if code]
        if not codes:
            return self.env["uom.uom"]
        uom = self.env["uom.uom"].search([("code", "in", codes)], limit=1)
        if not uom:
            uom = self.env["uom.uom"].search([("alias_ids.code", "in", codes)], limit=1)
        return uom

    def _parse_file(self):
        return self._parse_file_data(self.file)

    @api.model
    def _parse_file_data(self, file_data):
        try:
            return XmlParser().from_bytes(base64.b64decode(file_data))
        except ParserError as parser_error:
            # the stacktrace still reaches the log, it does help for support
            _logger.warning("Could not parse the imported file", exc_info=True)
            raise UserError(
                _(
                    "Could not read this file as the XML of an electronic fiscal"
                    " document. Make sure you uploaded the XML itself, not its"
                    " printed representation (PDF).\n\n%(error)s",
                    error=parser_error,
                )
            ) from parser_error
