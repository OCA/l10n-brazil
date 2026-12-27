# Copyright 2025-TODAY Akretion - Raphael Valyi <raphael.valyi@akretion.com>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/lgpl-3.0.en.html).

import logging
from unittest import mock

from odoo import Command, fields
from odoo.exceptions import UserError
from odoo.tests import Form, TransactionCase, tagged

from odoo.addons.l10n_br_fiscal.constants.fiscal import (
    DOCUMENT_STATE_CANCEL,
    DOCUMENT_STATE_DRAFT,
)
from odoo.addons.l10n_br_fiscal.tests.tools import assert_line_edit_mode_follows_group

_logger = logging.getLogger(__name__)


class PatchedForm(Form):
    def _cleanup_onchange(self, descr, value, current):
        """
        Ignore "ValueError: Unsupported M2M command 0" in test_move_entry.
        Not sure why this error happen, but it seems more like a bug in Form
        than in l10n_br_account, so we ignore it.
        """
        try:
            return super()._cleanup_onchange(descr, value, current)
        except ValueError as e:
            _logger.debug(f"ignoring error {e}")


@tagged("post_install", "-at_install")
class TestMoveEdition(TransactionCase):
    """
    Test basic invoicing scenarios through the user interface to ensure
    expected fields are presents and that the fiscal "decoration" works
    as expected in the account.move(.line).
    """

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        # A database that loaded a chart before the company country was set
        # can carry a stale account_fiscal_country_id (e.g. US): the latam
        # available-document-types domain then matches nothing and the
        # compute wipes l10n_latam_document_type_id, failing the Form flows
        # below with "l10n_latam_document_type_id is a required field".
        # A properly loaded Brazilian chart always has it on Brazil.
        if cls.company.account_fiscal_country_id != cls.env.ref("base.br"):
            cls.company.account_fiscal_country_id = cls.env.ref("base.br")
        cls.env = cls.env(
            context=dict(cls.env.context, allowed_company_ids=cls.company.ids)
        )
        cls.env.user.company_id = cls.company
        cls.out_invoice_account_id = cls.env["account.account"].create(
            {
                "company_ids": [Command.set(cls.company.ids)],
                "account_type": "asset_receivable",
                "code": "RECTEST",
                "name": "Test receivable account",
                "reconcile": True,
            }
        )

        cls.user = cls.env["res.users"].create(
            {
                "name": "Because I am accountman!",
                "login": "accountman",
                "password": "accountman",
                "groups_id": [
                    # we purposely don't give Fiscal access rights now to ensure
                    # non fiscal operations are still allowed
                    Command.set(cls.env.user.groups_id.ids),
                    Command.link(cls.env.ref("account.group_account_manager").id),
                    Command.link(cls.env.ref("account.group_account_user").id),
                ],
            }
        )
        cls.user.partner_id.email = "accountman@test.com"
        companies = cls.env["res.company"].search([])
        cls.user.write(
            {
                "company_ids": [Command.set(companies.ids)],
                "company_id": cls.company.id,
            }
        )

        cls.env = cls.env(
            user=cls.user, context=dict(cls.env.context, tracking_disable=True)
        )

        cls.non_br_partner = cls.env["res.partner"].create(
            {"name": "Non BR Invoicing Partner"}
        )
        cls.product_id = cls.env.ref("product.product_product_7")

    def test_move_entry(self):
        """
        Ensure Accounting Entries edition require no fiscal fields.
        """

        move_form = PatchedForm(
            self.env["account.move"].with_context(
                default_move_type="entry",
            )
        )
        move_form.ref = "some_ref"
        move_form.date = fields.Date.from_string("2025-01-01")

        with move_form.line_ids.new() as line_form:
            line_form.account_id = self.out_invoice_account_id
            line_form.debit = 10
        with self.assertRaises(UserError):  # ensure not balanced is still checked
            move_form.save()

        with move_form.line_ids.new() as line_form:
            line_form.account_id = self.out_invoice_account_id
            line_form.credit = 10
        move = move_form.save()
        self.assertFalse(move.fiscal_document_id)
        self.assertEqual(len(move.fiscal_document_ids), 0)
        move.action_post()
        self.assertEqual(move.state, "posted")
        move.button_cancel()
        self.assertEqual(move.state, "cancel")

    def test_out_non_fiscal_invoice(self):
        """
        Ensure customer Invoice with no fiscal document type can be edited.
        """

        move_form = Form(
            self.env["account.move"].with_context(
                default_move_type="out_invoice",
            )
        )
        move_form.partner_id = self.non_br_partner
        move_form.ref = "some_ref"
        # Set l10n_latam_document_type_id to avoid required field error
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
            move_form.l10n_latam_document_number = "00000001"
        with move_form.invoice_line_ids.new() as line_form:
            line_form.name = "some line label"
            line_form.price_unit = 42
        move = move_form.save()
        self.assertFalse(move.fiscal_document_id)
        self.assertEqual(len(move.fiscal_document_ids), 0)
        self.assertEqual(move.amount_total, 42)
        self.assertEqual(move.state, "draft")
        move.action_post()
        self.assertEqual(move.state, "posted")
        move.button_cancel()
        self.assertEqual(move.state, "cancel")

    def test_out_fiscal_invoice(self):
        """
        Ensure customer Invoice with a fiscal document be edited.
        """

        # now user needs to be a Fiscal User:
        self.user.groups_id += self.env.ref("l10n_br_fiscal.group_user")
        self.user.groups_id += self.env.ref("uom.group_uom")
        nfe_user_group = self.env.ref(
            "l10n_br_nfe.group_user", raise_if_not_found=False
        )
        if nfe_user_group:
            self.user.groups_id += nfe_user_group

        self.product_id.list_price = 150  # we will later test price_unit can be changed

        move_form = Form(
            self.env["account.move"].with_context(
                default_move_type="out_invoice",
                no_fiscal_recompute_on_create=True,
                default_company_id=self.company.id,
                force_line_fiscal_detail=True,
            )
        )
        move_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente5_pe")
        move_form.document_type_id = self.env.ref("l10n_br_fiscal.document_55")
        # Set l10n_latam_document_type_id to avoid required field error
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        with self.assertRaises(AssertionError):  # missing fiscal fields
            move_form.save()

        move_form.document_serie_id = self.env.ref(
            "l10n_br_fiscal.empresa_lc_document_55_serie_1"
        )
        # Re-set l10n_latam_document_type_id after setting document_serie_id
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        with self.assertRaises(AssertionError):  # missing fiscal fields
            move_form.save()

        move_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        move_form.ind_final = "1"
        with move_form.invoice_line_ids.new() as line_form:
            original_method = type(
                self.env["l10n_br_fiscal.operation.line"]
            ).map_fiscal_taxes

            def wrapped_method(self, *args, **kwargs):
                return original_method(self, *args, **kwargs)

            with mock.patch.object(
                type(self.env["l10n_br_fiscal.operation.line"]),
                "map_fiscal_taxes",
                side_effect=wrapped_method,
                autospec=True,
            ) as mocked:
                line_form.product_id = self.product_id

            # ensure the tax engine is called with the proper
            # parameters, especially ind_final
            # as it is related=document_id.ind_final
            # which is converted to move_id.ind_final to work live
            mocked.assert_called_with(
                self.env.ref("l10n_br_fiscal.fo_venda_revenda"),
                company=move_form.company_id,
                partner=move_form.partner_id,
                product=self.product_id,
                ncm=self.product_id.ncm_id,
                nbm=self.env["l10n_br_fiscal.nbm"],
                nbs=self.env["l10n_br_fiscal.nbs"],
                cest=self.env["l10n_br_fiscal.cest"],
                city_taxation_code=self.env["l10n_br_fiscal.city.taxation.code"],
                national_taxation_code=self.env[
                    "l10n_br_fiscal.national.taxation.code"
                ],
                service_type=self.env["l10n_br_fiscal.service.type"],
                ind_final="1",
                tax_classification=self.env.ref(
                    "l10n_br_fiscal.fo_venda_revenda"
                )._get_tax_classification(move_form.company_id),
                reference_date=False,
            )

            # ensure manually setting a product_uom_id is properly sync'ed:
            self.assertEqual(
                line_form.product_uom_id, self.env.ref("uom.product_uom_unit")
            )
            self.assertEqual(line_form.uot_id, self.env.ref("uom.product_uom_unit"))
            line_form.product_uom_id = self.env.ref("l10n_br_fiscal.UOM_PC")
            self.assertEqual(line_form.uot_id, self.env.ref("l10n_br_fiscal.UOM_PC"))
            line_form.uot_id = self.env.ref("uom.product_uom_unit")

            line_form.price_unit = 42
            line_form.quantity = 5

            self.assertEqual(len(line_form.fiscal_tax_ids), 6)
            self.assertEqual(
                line_form.icms_tax_id, self.env.ref("l10n_br_fiscal.tax_icms_7")
            )
            self.assertEqual(
                line_form.ipi_tax_id, self.env.ref("l10n_br_fiscal.tax_ipi_nt")
            )
            self.assertAlmostEqual(line_form.icms_value, 14.7, places=2)

            line_form.quantity = 10
            self.assertAlmostEqual(line_form.icms_value, 29.40, places=2)

            line_form.fiscal_operation_line_id = self.env.ref(
                "l10n_br_fiscal.fo_venda_venda"
            )
            self.assertEqual(len(line_form.fiscal_tax_ids), 6)
            self.assertEqual(
                line_form.icms_tax_id, self.env.ref("l10n_br_fiscal.tax_icms_7")
            )
            self.assertEqual(
                line_form.ipi_tax_id, self.env.ref("l10n_br_fiscal.tax_ipi_5")
            )

            # ensure manually setting a ncm_id is properly saved (not recomputed):
            line_form.ncm_id = self.env.ref("l10n_br_fiscal.ncm_94013090")

            # ensure manually setting a xx_tax_id is properly saved (not recomputed):
            line_form.icms_tax_id = self.env.ref("l10n_br_fiscal.tax_icms_18")
            self.assertEqual(line_form.icms_value, 79.38)
            self.assertEqual(
                line_form.ipi_tax_id, self.env.ref("l10n_br_fiscal.tax_ipi_5")
            )
            line_form.icmsfcp_base = line_form.price_unit
            line_form.icmsfcp_value = 3  # ensure manually setting FCP value works
            self.assertEqual(line_form.icmsfcp_value, 3)

        self.assertEqual(move_form.amount_untaxed, 420)

        # Re-set l10n_latam_document_type_id before saving
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move = move_form.save()

        self.assertEqual(move.state, "draft")
        self.assertEqual(move.state_edoc, DOCUMENT_STATE_DRAFT)
        self.assertEqual(move.fiscal_document_id.document_serie, "1")
        self.assertTrue(move.fiscal_document_id)
        self.assertEqual(len(move.fiscal_document_ids), 1)
        self.assertEqual(len(move.fiscal_line_ids), 1)

        # test "shadowed" fields:
        self.assertEqual(move.partner_id, move.fiscal_document_id.partner_id)
        self.assertEqual(move.currency_id, move.fiscal_document_id.currency_id)
        self.assertEqual(move.company_id, move.fiscal_document_id.company_id)
        self.assertEqual(move.user_id, move.fiscal_document_id.user_id)

        # test "shadowed" line fields:
        aml = move.line_ids.filtered(lambda line: line.product_id)[0]
        fisc_line = move.fiscal_line_ids[0]
        self.assertEqual(aml.product_id, fisc_line.product_id)
        self.assertEqual(aml.name, fisc_line.name)
        self.assertEqual(aml.price_unit, 42)
        self.assertEqual(aml.quantity, 10)
        self.assertEqual(aml.quantity, fisc_line.quantity)
        self.assertEqual(aml.price_unit, fisc_line.price_unit)

        self.assertEqual(
            aml.fiscal_operation_line_id,
            self.env.ref("l10n_br_fiscal.fo_venda_venda"),
        )

        self.assertEqual(
            aml.icms_tax_id.name, self.env.ref("l10n_br_fiscal.tax_icms_18").name
        )
        self.assertEqual(aml.ipi_tax_id, self.env.ref("l10n_br_fiscal.tax_ipi_5"))
        self.assertEqual(aml.icms_value, 79.38)
        self.assertEqual(aml.icmsfcp_base, aml.price_unit)
        self.assertEqual(aml.icmsfcp_value, 3)

        # NCM entered manually must be maintained,
        # it must not be the same as the product.
        self.assertEqual(
            aml.ncm_id.code, self.env.ref("l10n_br_fiscal.ncm_94013090").code
        )
        self.assertNotEqual(aml.ncm_id.code, self.product_id.ncm_id.code)

        self.assertEqual(aml.uom_id, self.env.ref("l10n_br_fiscal.UOM_PC"))
        self.assertEqual(aml.uot_id, self.env.ref("uom.product_uom_unit"))
        self.assertEqual(
            aml.fiscal_document_line_id.uom_id, self.env.ref("l10n_br_fiscal.UOM_PC")
        )
        self.assertEqual(
            aml.fiscal_document_line_id.uot_id, self.env.ref("uom.product_uom_unit")
        )

        self.assertTrue(move.tax_totals, "tax_totals must not be empty.")
        self.assertAlmostEqual(
            move.tax_totals["total_amount_currency"],
            move.amount_total,
            places=2,
            msg="tax_totals widget total should match the invoice amount_total.",
        )

        move.action_post()
        self.assertEqual(move.state, "posted")
        move.button_cancel()
        self.assertEqual(move.state, "cancel")
        move.button_draft()
        self.assertEqual(move.state, "draft")

    def test_out_fiscal_invoice_cancel_without_sefaz_event_can_back_to_draft(self):
        """Ensure local cancel (without SEFAZ cancel event) can return to draft."""

        self.user.groups_id += self.env.ref("l10n_br_fiscal.group_user")
        self.user.groups_id += self.env.ref("uom.group_uom")
        nfe_user_group = self.env.ref(
            "l10n_br_nfe.group_user", raise_if_not_found=False
        )
        if nfe_user_group:
            self.user.groups_id += nfe_user_group

        move_form = Form(
            self.env["account.move"].with_context(
                default_move_type="out_invoice",
            )
        )
        move_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente5_pe")
        move_form.document_type_id = self.env.ref("l10n_br_fiscal.document_55")
        move_form.document_serie_id = self.env.ref(
            "l10n_br_fiscal.empresa_lc_document_55_serie_1"
        )
        move_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        move_form.ind_final = "1"
        with move_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.product_id
            line_form.price_unit = 42
        move = move_form.save()

        move.action_post()
        move.button_cancel()

        self.assertEqual(move.state_edoc, DOCUMENT_STATE_CANCEL)

        move.button_draft()
        self.assertEqual(move.state, "draft")
        self.assertEqual(move.state_edoc, DOCUMENT_STATE_DRAFT)

    def test_in_non_fiscal_invoice(self):
        """
        Ensure supplier Invoice with no fiscal document type can be edited.
        """

        move_form = Form(
            self.env["account.move"].with_context(
                default_move_type="in_invoice",
            )
        )
        move_form.partner_id = self.non_br_partner
        move_form.ref = "some_ref"
        move_form.invoice_date = fields.Date.from_string("2025-01-01")
        # Set l10n_latam_document_type_id to avoid required field error
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
            move_form.l10n_latam_document_number = "00000001"
        with move_form.invoice_line_ids.new() as line_form:
            line_form.name = "some line label"
            line_form.price_unit = 42
        move = move_form.save()
        self.assertFalse(move.fiscal_document_id)
        self.assertEqual(len(move.fiscal_document_ids), 0)
        self.assertEqual(move.amount_total, 42)
        self.assertEqual(move.state, "draft")
        move.action_post()
        self.assertEqual(move.state, "posted")
        move.button_cancel()
        self.assertEqual(move.state, "cancel")

    def test_in_fiscal_invoice(self):
        """
        Ensure customer Invoice with a fiscal document be edited.
        """

        # now user needs to be a Fiscal User:
        self.user.groups_id += self.env.ref("l10n_br_fiscal.group_user")
        nfe_user_group = self.env.ref(
            "l10n_br_nfe.group_user", raise_if_not_found=False
        )
        if nfe_user_group:
            self.user.groups_id += nfe_user_group

        move_form = Form(
            self.env["account.move"].with_context(
                default_move_type="in_invoice",
            )
        )
        move_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente5_pe")
        move_form.document_type_id = self.env.ref("l10n_br_fiscal.document_55")
        # Set l10n_latam_document_type_id to avoid required field error
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        with self.assertRaises(AssertionError):  # missing fiscal fields
            move_form.save()

        move_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_compras")

        with self.assertRaises(AssertionError):  # not visible for supplier invoice
            move_form.document_serie_id = self.env.ref(
                "l10n_br_fiscal.empresa_lc_document_55_serie_1"
            )

        with self.assertRaises(AssertionError):  # missing fiscal fields
            move_form.save()

        move_form.document_serie = "1"
        move_form.document_number = "123"
        move_form.invoice_date = fields.Date.from_string("2025-01-01")

        with move_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.product_id
            line_form.price_unit = 42
            line_form.quantity = 42

        # Re-set l10n_latam_document_type_id before saving
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
            move_form.l10n_latam_document_number = "00000001"
        move = move_form.save()

        self.assertEqual(move.state, "draft")
        self.assertEqual(move.state_edoc, DOCUMENT_STATE_DRAFT)
        self.assertEqual(move.fiscal_document_id.document_serie, "1")
        self.assertTrue(move.fiscal_document_id)
        self.assertEqual(len(move.fiscal_document_ids), 1)
        self.assertEqual(len(move.fiscal_line_ids), 1)

        # test "shadowed" fields:
        self.assertEqual(move.partner_id, move.fiscal_document_id.partner_id)
        self.assertEqual(move.currency_id, move.fiscal_document_id.currency_id)
        self.assertEqual(move.company_id, move.fiscal_document_id.company_id)
        self.assertEqual(move.user_id, move.fiscal_document_id.user_id)

        # test "shadowed" line fields:
        aml = move.line_ids.filtered(lambda line: line.product_id)[0]
        fisc_line = move.fiscal_line_ids[0]
        self.assertEqual(aml.product_id, fisc_line.product_id)
        self.assertEqual(aml.name, fisc_line.name)
        self.assertEqual(aml.quantity, fisc_line.quantity)
        self.assertEqual(aml.price_unit, fisc_line.price_unit)

        self.assertEqual(
            aml.fiscal_operation_line_id,
            self.env.ref("l10n_br_fiscal.fo_compras_compras_comercializacao"),
        )

        move.action_post()
        self.assertEqual(move.state, "posted")
        move.button_cancel()
        self.assertEqual(move.state, "cancel")
        move.button_draft()
        self.assertEqual(move.state, "draft")

    def test_product_fiscal_price_and_qty_edition(self):
        self.user.groups_id += self.env.ref("l10n_br_fiscal.group_user")
        nfe_user_group = self.env.ref(
            "l10n_br_nfe.group_user", raise_if_not_found=False
        )
        if nfe_user_group:
            self.user.groups_id += nfe_user_group

        move_form = Form(
            self.env["account.move"].with_context(
                default_move_type="out_invoice",
                force_line_fiscal_detail=True,
            )
        )
        move_form.company_id = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        move_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        move_form.document_type_id = self.env.ref("l10n_br_fiscal.document_55")
        # Set l10n_latam_document_type_id to avoid required field error
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move_form.document_serie_id = self.env.ref(
            "l10n_br_fiscal.empresa_lc_document_55_serie_1"
        )
        move_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        move_form.ind_final = "1"
        product_id = self.env.ref("product.product_product_6")
        product_id.list_price = 100
        with move_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.product_id
            line_form.price_unit = 110
            line_form.quantity = 10
            line_form.fiscal_price = 112
            line_form.fiscal_quantity = 5

        # Re-set l10n_latam_document_type_id before saving
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move = move_form.save()
        self.assertEqual(move.fiscal_line_ids[0].price_unit, 110)
        self.assertEqual(move.fiscal_line_ids[0].fiscal_price, 112)
        self.assertEqual(move.fiscal_line_ids[0].quantity, 10)
        self.assertEqual(move.fiscal_line_ids[0].fiscal_quantity, 5)

    def test_product_fiscal_factor(self):
        self.user.groups_id += self.env.ref("l10n_br_fiscal.group_user")
        nfe_user_group = self.env.ref(
            "l10n_br_nfe.group_user", raise_if_not_found=False
        )
        if nfe_user_group:
            self.user.groups_id += nfe_user_group

        move_form = Form(
            self.env["account.move"].with_context(
                default_move_type="out_invoice",
            )
        )
        move_form.company_id = self.env.ref("l10n_br_base.empresa_lucro_presumido")
        move_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        move_form.document_type_id = self.env.ref("l10n_br_fiscal.document_55")
        # Set l10n_latam_document_type_id to avoid required field error
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move_form.document_serie_id = self.env.ref(
            "l10n_br_fiscal.empresa_lc_document_55_serie_1"
        )
        move_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        product_id = self.env.ref("product.product_product_6")
        product_id.uot_factor = 2
        with move_form.invoice_line_ids.new() as line_form:
            line_form.product_id = product_id
            line_form.price_unit = 100
            line_form.quantity = 10

        # Re-set l10n_latam_document_type_id before saving
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        doc = move_form.save()
        self.assertEqual(doc.fiscal_line_ids[0].price_unit, 100)
        self.assertEqual(doc.fiscal_line_ids[0].fiscal_price, 50)
        self.assertEqual(doc.fiscal_line_ids[0].quantity, 10)
        self.assertEqual(doc.fiscal_line_ids[0].fiscal_quantity, 20)

    def test_move_landed_costs_by_line_and_by_total(self):
        """
        Tests landed cost scenarios on an account.move form.
        1. By Line: Enters costs on lines and verifies the header totals.
        2. By Total: Enters costs on the header and verifies distribution to lines.
        """
        self.user.groups_id += self.env.ref("l10n_br_fiscal.group_user")
        self.user.groups_id += self.env.ref("l10n_br_account.group_line_fiscal_detail")

        product1 = self.env.ref("product.product_product_6")
        product2 = self.env.ref("product.product_product_7")

        # Part 1: Test with delivery_costs = 'line'
        self.company.delivery_costs = "line"
        move_form = Form(
            self.env["account.move"].with_context(default_move_type="out_invoice")
        )
        move_form.company_id = self.company
        move_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        move_form.document_type_id = self.env.ref("l10n_br_fiscal.document_55")
        # Set l10n_latam_document_type_id to avoid required field error
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move_form.document_serie_id = self.env.ref(
            "l10n_br_fiscal.empresa_lc_document_55_serie_1"
        )
        move_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")

        with move_form.invoice_line_ids.new() as line1:
            line1.product_id = product1
            line1.fiscal_operation_line_id = self.env.ref(
                "l10n_br_fiscal.fo_venda_venda"
            )
            line1.price_unit = 1000.0
            line1.quantity = 2.0
            line1.freight_value = 10.0
            line1.insurance_value = 20.0
            line1.other_value = 5.0

        with move_form.invoice_line_ids.new() as line2:
            line2.product_id = product2
            line2.fiscal_operation_line_id = self.env.ref(
                "l10n_br_fiscal.fo_venda_venda"
            )
            line2.price_unit = 500.0
            line2.quantity = 1.0
            line2.freight_value = 4.0
            line2.insurance_value = 6.0
            line2.other_value = 2.0

        # Re-set l10n_latam_document_type_id before saving
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move = move_form.save()

        self.assertEqual(move.company_id.delivery_costs, "line")
        self.assertAlmostEqual(move.amount_freight_value, 14.0)
        self.assertAlmostEqual(move.amount_insurance_value, 26.0)
        self.assertAlmostEqual(move.amount_other_value, 7.0)
        self.assertAlmostEqual(move.fiscal_amount_untaxed, 2547.00)
        # Corrected assertion: (2035 * 3.25%) + (512 * 5%) = 66.14 + 25.60 = 91.74
        self.assertAlmostEqual(move.fiscal_amount_tax, 91.74, places=2)
        # Corrected assertion: 2547.00 + 91.74 = 2638.74
        self.assertAlmostEqual(move.fiscal_amount_total, 2638.74, places=2)
        self.assertAlmostEqual(move.amount_total, 2638.74, places=2)

        # Part 2: Test with delivery_costs = 'total'
        self.company.delivery_costs = "total"
        move_form_edit = Form(move)
        move_form_edit.amount_freight_value = 30.0
        move_form_edit.amount_insurance_value = 60.0
        move_form_edit.amount_other_value = 90.0
        move_after_total_update = move_form_edit.save()

        line1 = move_after_total_update.invoice_line_ids[0]
        line2 = move_after_total_update.invoice_line_ids[1]

        self.assertAlmostEqual(line1.freight_value, 24.0)
        self.assertAlmostEqual(line2.freight_value, 6.0)
        self.assertAlmostEqual(line1.insurance_value, 48.0)
        self.assertAlmostEqual(line2.insurance_value, 12.0)
        self.assertAlmostEqual(line1.other_value, 72.0)
        self.assertAlmostEqual(line2.other_value, 18.0)
        self.assertAlmostEqual(move_after_total_update.fiscal_amount_untaxed, 2680.00)
        self.assertAlmostEqual(
            move_after_total_update.fiscal_amount_tax, 96.48, places=2
        )
        self.assertAlmostEqual(
            move_after_total_update.fiscal_amount_total, 2776.48, places=2
        )
        self.assertAlmostEqual(move_after_total_update.amount_total, 2776.48, places=2)

    def _setup_fiscal_user(self):
        """Grant fiscal groups needed for invoice tests with fiscal documents."""
        self.user.groups_id += self.env.ref("l10n_br_fiscal.group_user")
        nfe_user_group = self.env.ref(
            "l10n_br_nfe.group_user", raise_if_not_found=False
        )
        if nfe_user_group:
            self.user.groups_id += nfe_user_group

    def _create_fiscal_invoice_form(self, partner):
        """Create a fiscal invoice Form pre-filled with the given partner."""
        move_form = Form(
            self.env["account.move"].with_context(
                default_move_type="out_invoice",
            )
        )
        move_form.partner_id = partner
        move_form.document_type_id = self.env.ref("l10n_br_fiscal.document_55")
        # Set l10n_latam_document_type_id to avoid required field error
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move_form.document_serie_id = self.env.ref(
            "l10n_br_fiscal.empresa_lc_document_55_serie_1"
        )
        move_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        return move_form

    def test_latam_document_type_follows_fiscal_document_type(self):
        """An invoice created with a fiscal document type other than the first
        LATAM one (NF-e) must not be born as NF-e: the LATAM type follows the
        fiscal one, as in an invoice created by the sales flow (e.g. NFS-e)."""
        if "l10n_latam.document.type" not in self.env:
            self.skipTest("l10n_latam_invoice_document is not installed")
        self._setup_fiscal_user()
        partner = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        latam_type = self.env["l10n_latam.document.type"]
        nfse = latam_type.search(
            [("code", "=", "SE"), ("country_id", "=", self.env.ref("base.br").id)]
        )
        nfe = latam_type.search(
            [("code", "=", "55"), ("country_id", "=", self.env.ref("base.br").id)]
        )
        self.assertTrue(nfse and nfe)
        # a new journal: the use-documents flag cannot change once the journal
        # has posted invoices
        journal = self.env["account.journal"].create(
            {
                "name": "LATAM docs",
                "code": "LTMD",
                "type": "sale",
                "company_id": self.company.id,
                "l10n_latam_use_documents": True,
            }
        )
        move = self.env["account.move"].create(
            {
                "move_type": "out_invoice",
                "journal_id": journal.id,
                "partner_id": partner.id,
                "company_id": self.company.id,
                "invoice_date": fields.Date.from_string("2025-01-01"),
                "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_venda").id,
                "document_type_id": self.env.ref("l10n_br_fiscal.document_SE").id,
            }
        )
        self.assertEqual(move.l10n_latam_document_type_id, nfse)

        # changing the fiscal type of a draft invoice moves the LATAM one too
        move.document_type_id = self.env.ref("l10n_br_fiscal.document_55")
        self.assertEqual(move.l10n_latam_document_type_id, nfe)

    def test_manual_icms_cst(self):
        self._setup_fiscal_user()
        form = self._create_fiscal_invoice_form(
            self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        )
        with form.invoice_line_ids.new() as line:
            line.product_id = self.product_id
            line.price_unit = 100
            self.assertTrue(line.icms_tax_id)
            self.assertTrue(line.icms_cst_id)
        move = form.save()
        manual_cst = self.env.ref("l10n_br_fiscal.cst_icms_40")
        with Form(move) as form:
            with form.invoice_line_ids.edit(0) as line:
                line.icms_tax_id = self.env["l10n_br_fiscal.tax"]
                self.assertFalse(line.icms_cst_id)
                line.icms_cst_id = manual_cst
                line.quantity = 2
                self.assertEqual(line.icms_cst_id, manual_cst)
        self.assertEqual(move.invoice_line_ids.icms_cst_id, manual_cst)
        self.assertEqual(
            move.invoice_line_ids.fiscal_document_line_id.icms_cst_id, manual_cst
        )

    def test_lines_added_after_first_save_book_fiscal_amounts(self):
        self._setup_fiscal_user()
        partner = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        move = self._create_fiscal_invoice_form(partner).save()

        move.write(
            {
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product_id.id,
                            "quantity": 2.0,
                            "price_unit": 1000.0,
                            "fiscal_operation_id": move.fiscal_operation_id.id,
                            "fiscal_operation_line_id": self.env.ref(
                                "l10n_br_fiscal.fo_venda_venda"
                            ).id,
                        }
                    )
                ],
            }
        )

        product_line = move.line_ids.filtered(
            lambda line: line.display_type == "product"
        )
        term_lines = move.line_ids.filtered(
            lambda line: line.display_type == "payment_term"
        )
        self.assertTrue(product_line.tax_ids)
        expected_product = move.direction_sign * (
            product_line.fiscal_amount_total
            - product_line.amount_tax_included
            - product_line.amount_tax_not_included
        )
        self.assertAlmostEqual(product_line.balance, expected_product, places=2)
        self.assertAlmostEqual(
            sum(term_lines.mapped("balance")),
            -move.direction_sign * move.amount_total,
            places=2,
        )
        self.assertAlmostEqual(move.amount_residual, move.amount_total, places=2)

    def test_line_added_after_first_save_keeps_balance(self):
        """A fiscal invoice saved header first and lines later must balance,
        even though the web client sends its own tax_totals along."""
        self._setup_fiscal_user()
        partner = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        move = self._create_fiscal_invoice_form(partner).save()
        self.assertFalse(move.invoice_line_ids)

        move.write(
            {
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product_id.id,
                            "quantity": 1.0,
                            "price_unit": 100.0,
                            "fiscal_operation_id": move.fiscal_operation_id.id,
                            "fiscal_operation_line_id": self.env.ref(
                                "l10n_br_fiscal.fo_venda_venda"
                            ).id,
                        }
                    )
                ],
            }
        )
        tax_lines = move.line_ids.filtered(lambda line: line.display_type == "tax")
        self.assertTrue(tax_lines)
        tax_amounts = {line.id: line.amount_currency for line in tax_lines}

        move.write(
            {
                "tax_totals": {
                    "subtotals": [
                        {
                            "tax_groups": [
                                {
                                    "id": line.tax_group_id.id,
                                    "tax_amount_currency": abs(line.amount_currency)
                                    + 100.0,
                                }
                                for line in tax_lines
                            ]
                        }
                    ],
                    "base_amount_currency": move.amount_untaxed,
                    "tax_amount_currency": move.amount_tax + 100.0,
                    "total_amount_currency": move.amount_total + 100.0,
                },
            }
        )

        self.assertAlmostEqual(
            sum(move.line_ids.mapped("debit")),
            sum(move.line_ids.mapped("credit")),
            places=2,
        )
        for line in tax_lines:
            self.assertEqual(line.amount_currency, tax_amounts[line.id])

    def test_create_maps_fiscal_taxes_from_stored_fiscal_line(self):
        """Creating an invoice line must map its fiscal taxes from the stored
        fiscal line: the tax_ids precompute mapped a throwaway copy too."""
        self._setup_fiscal_user()
        fiscal_operation = self.env.ref("l10n_br_fiscal.fo_venda")
        operation_line = self.env.ref("l10n_br_fiscal.fo_venda_venda")
        operation_line_class = type(self.env["l10n_br_fiscal.operation.line"])

        with mock.patch.object(
            operation_line_class,
            "map_fiscal_taxes",
            side_effect=operation_line_class.map_fiscal_taxes,
            autospec=True,
        ) as mocked:
            move = self.env["account.move"].create(
                {
                    "move_type": "out_invoice",
                    "partner_id": self.env.ref(
                        "l10n_br_base.res_partner_cliente1_sp"
                    ).id,
                    "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                    "fiscal_operation_id": fiscal_operation.id,
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "product_id": self.product_id.id,
                                "price_unit": 100.0,
                                "fiscal_operation_id": fiscal_operation.id,
                                "fiscal_operation_line_id": operation_line.id,
                            }
                        )
                    ],
                }
            )

        # One mapping for the fiscal line creation and one for the forced
        # recompute in account.move.line.create(); the tax_ids precompute
        # added a third mapping on a throwaway copy of the fiscal line.
        self.assertEqual(mocked.call_count, 2)
        self.assertTrue(move.invoice_line_ids.tax_ids)

    def test_fiscal_line_proxies_written_once(self):
        """The proxies of a new fiscal line are not written again, and they
        follow the product and the quantity given to the fiscal line itself."""
        self._setup_fiscal_user()
        fiscal_line_class = type(self.env["l10n_br_fiscal.document.line"])
        with mock.patch.object(
            fiscal_line_class,
            "write",
            side_effect=fiscal_line_class.write,
            autospec=True,
        ) as mocked:
            move = self.env["account.move"].create(
                {
                    "move_type": "out_invoice",
                    "partner_id": self.env.ref(
                        "l10n_br_base.res_partner_cliente1_sp"
                    ).id,
                    "document_type_id": self.env.ref("l10n_br_fiscal.document_55").id,
                    "fiscal_operation_id": self.env.ref("l10n_br_fiscal.fo_venda").id,
                    "invoice_line_ids": [
                        Command.create(
                            {
                                "product_id": self.product_id.id,
                                "quantity": 2,
                                "price_unit": 100.0,
                                "fiscal_operation_id": self.env.ref(
                                    "l10n_br_fiscal.fo_venda"
                                ).id,
                                "fiscal_operation_line_id": self.env.ref(
                                    "l10n_br_fiscal.fo_venda_venda"
                                ).id,
                            }
                        )
                    ],
                }
            )
        written = {name for call in mocked.call_args_list for name in call.args[1]}
        self.assertFalse(written & {"proxy_product_id", "proxy_quantity"})

        line = move.invoice_line_ids
        fiscal_line = line.fiscal_document_line_id
        self.assertEqual(fiscal_line.product_id, line.product_id)
        self.assertEqual(fiscal_line.quantity, 2)

        product = self.env.ref("product.product_product_8")
        fiscal_line.write({"product_id": product.id, "quantity": 4})
        self.assertEqual(fiscal_line.proxy_product_id, product)
        self.assertEqual(fiscal_line.proxy_quantity, 4)

        line.write({"quantity": 3})
        self.assertEqual(fiscal_line.quantity, 3)

    def test_payment_term_on_a_saved_draft_without_operation_line(self):
        """Choosing the payment term after saving a line that no operation line
        matches keeps the receivable."""
        self._setup_fiscal_user()
        partner = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        move = self._create_fiscal_invoice_form(partner).save()
        move.write(
            {
                "invoice_line_ids": [
                    Command.create(
                        {
                            "product_id": self.product_id.id,
                            "quantity": 2.0,
                            "price_unit": 50.0,
                            "fiscal_operation_id": move.fiscal_operation_id.id,
                            "fiscal_operation_line_id": self.env.ref(
                                "l10n_br_fiscal.fo_venda_venda"
                            ).id,
                        }
                    )
                ],
            }
        )
        move.invoice_line_ids.fiscal_operation_line_id = False
        self.env.flush_all()
        self.env.invalidate_all()

        with Form(move) as form:
            form.invoice_payment_term_id = self.env.ref(
                "account.account_payment_term_30days"
            )

        receivable = move.line_ids.filtered(
            lambda line: line.account_id.account_type == "asset_receivable"
        )
        self.assertEqual(len(receivable), 1)
        self.assertEqual(sum(receivable.mapped("debit")), move.amount_total)

    def test_ind_final_propagation_on_manual_change(self):
        """Changing ind_final directly on a saved invoice must propagate
        to the fiscal document lines."""
        self._setup_fiscal_user()
        partner = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        partner.ind_final = "1"

        move_form = self._create_fiscal_invoice_form(partner)
        with move_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.product_id
            line_form.price_unit = 100.0
            line_form.quantity = 1.0

        # Re-set l10n_latam_document_type_id before saving
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move = move_form.save()
        fiscal_line = move.fiscal_line_ids[0]
        self.assertEqual(move.ind_final, "1")
        self.assertEqual(fiscal_line.ind_final, "1")

        # Manually change ind_final on the invoice
        move.write({"ind_final": "0"})
        self.assertEqual(move.ind_final, "0")
        self.assertEqual(fiscal_line.ind_final, "0")

    def test_ind_final_propagation_on_partner_change(self):
        """Changing partner_id on a saved invoice must propagate ind_final
        to the fiscal document lines when the new partner differs."""
        self._setup_fiscal_user()
        partner_final = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        partner_final.ind_final = "1"
        partner_not_final = self.env.ref("l10n_br_base.res_partner_cliente5_pe")
        partner_not_final.ind_final = "0"

        move_form = self._create_fiscal_invoice_form(partner_final)
        with move_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.product_id
            line_form.price_unit = 100.0
            line_form.quantity = 1.0

        # Re-set l10n_latam_document_type_id before saving
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move = move_form.save()
        fiscal_line = move.fiscal_line_ids[0]
        self.assertEqual(move.ind_final, "1")
        self.assertEqual(fiscal_line.ind_final, "1")

        # Change to a partner with ind_final="0"
        move.write({"partner_id": partner_not_final.id})
        self.assertEqual(move.ind_final, "0")
        self.assertEqual(fiscal_line.ind_final, "0")

    def test_ind_final_non_contributor_on_invoice_form(self):
        """On the invoice form the partner usually comes before the operation:
        an outgoing invoice to a non-contributor must still end as a final
        consumer operation (NF-e rejection 696)."""
        self._setup_fiscal_user()
        partner = self.env.ref("l10n_br_base.res_partner_cliente9_mg")
        partner.ind_final = "0"
        self.assertEqual(partner.ind_ie_dest, "9")

        move_form = self._create_fiscal_invoice_form(partner)
        with move_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.product_id
            line_form.price_unit = 100.0
            line_form.quantity = 1.0
        self.assertEqual(move_form.ind_final, "1")

        move = move_form.save()
        self.assertEqual(move.ind_final, "1")
        self.assertEqual(move.fiscal_line_ids[0].ind_final, "1")

    def test_ind_final_propagation_on_form_partner_change(self):
        """Changing partner_id on an unsaved invoice form must propagate
        ind_final to existing lines both in the form and after saving."""
        self._setup_fiscal_user()
        partner_final = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        partner_final.ind_final = "1"
        partner_not_final = self.env.ref("l10n_br_base.res_partner_cliente5_pe")
        partner_not_final.ind_final = "0"

        move_form = self._create_fiscal_invoice_form(partner_final)
        with move_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.product_id
            line_form.price_unit = 100.0
            line_form.quantity = 1.0

        self.assertEqual(move_form.ind_final, "1")

        # Change partner without saving
        move_form.partner_id = partner_not_final
        self.assertEqual(move_form.ind_final, "0")

        # Verify after saving
        # Re-set l10n_latam_document_type_id before saving
        latam_doc_type = "l10n_latam.document.type" in self.env and self.env[
            "l10n_latam.document.type"
        ].search(
            [
                ("code", "=", "55"),
                ("country_id", "=", self.env.ref("base.br").id),
            ],
            limit=1,
        )
        if latam_doc_type and move_form.l10n_latam_use_documents:
            move_form.l10n_latam_document_type_id = latam_doc_type
        move = move_form.save()
        fiscal_line = move.fiscal_line_ids[0]
        self.assertEqual(move.ind_final, "0")
        self.assertEqual(fiscal_line.ind_final, "0")

    def test_get_view_cache_follows_fiscal_detail_group(self):
        assert_line_edit_mode_follows_group(
            self,
            "account.move",
            "invoice_line_ids",
            [
                "account.group_account_invoice",
                "l10n_br_account.group_line_fiscal_detail",
            ],
            self.company,
        )

    def test_tax_classification_change_applies_cbs_ibs_reduction(self):
        """Picking a tax classification on an invoice line must apply its
        CBS/IBS taxes, including their base reduction (OCA/l10n-brazil#5627)."""
        self._setup_fiscal_user()
        partner = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        classification = self.env.ref("l10n_br_fiscal.tax_classification_200046")

        move_form = self._create_fiscal_invoice_form(partner)
        with move_form.invoice_line_ids.new() as line_form:
            line_form.product_id = self.product_id
            line_form.price_unit = 100.0
            line_form.quantity = 1.0
            line_form.tax_classification_id = classification

            self.assertEqual(line_form.cbs_tax_id, classification.tax_cbs_id)
            self.assertEqual(line_form.ibs_tax_id, classification.tax_ibs_id)
            self.assertEqual(line_form.cbs_reduction, 50.0)
            self.assertEqual(line_form.ibs_reduction, 50.0)

        line = move_form.save().invoice_line_ids
        self.assertEqual(line.tax_classification_id, classification)
        self.assertEqual(line.cbs_tax_id, classification.tax_cbs_id)
        self.assertEqual(line.ibs_tax_id, classification.tax_ibs_id)
        self.assertIn(classification.tax_cbs_id, line.fiscal_tax_ids)
        self.assertIn(classification.tax_ibs_id, line.fiscal_tax_ids)
        self.assertEqual(line.cbs_reduction, 50.0)
        self.assertEqual(line.ibs_reduction, 50.0)
