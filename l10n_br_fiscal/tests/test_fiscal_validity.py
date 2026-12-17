# Copyright 2026 Akretion - Renato Lima <renato.lima@akretion.com.br>
# License AGPL-3.0 or later (https://www.gnu.org/licenses/agpl).

from odoo import Command, fields
from odoo.tests import Form, TransactionCase, tagged

from .tools import load_fiscal_fixture_files


class TestTaxDefinitionValidity(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_fiscal_fixture_files(cls.env)
        cls.today = fields.Datetime.now()

    def _create_tax_definition(self, code, **kwargs):
        vals = {
            "tax_group_id": self.env.ref("l10n_br_fiscal.tax_group_icms").id,
            "code": code,
            "name": f"Test Tax Definition {code}",
            "state": "approved",
        }
        vals.update(kwargs)
        return self.env["l10n_br_fiscal.tax.definition"].create(vals)

    def _create_future_tax_definition(self, code):
        return self._create_tax_definition(
            code,
            date_start=fields.Datetime.add(self.today, days=5),
            state_from_id=self.env.ref("base.state_br_sp").id,
            state_to_ids=[Command.set(self.env.ref("base.state_br_mg").ids)],
        )

    def _map(self, tax_definition, reference_date=None):
        return tax_definition.map_tax_definition(
            self.env.ref("l10n_br_base.empresa_lucro_presumido"),
            self.env.ref("l10n_br_base.res_partner_cliente9_mg"),
            self.env.ref("product.product_product_7"),
            city_taxation_code=self.env["l10n_br_fiscal.city.taxation.code"],
            national_taxation_code=self.env["l10n_br_fiscal.national.taxation.code"],
            service_type=self.env["l10n_br_fiscal.service.type"],
            reference_date=reference_date,
        )

    def test_map_tax_definition_excludes_out_of_validity_records(self):
        tax_definition = self._create_future_tax_definition("TDV003")
        self.assertNotIn(tax_definition, self._map(tax_definition))

    def test_future_rule_is_found_on_its_date(self):
        tax_definition = self._create_future_tax_definition("TDV004")
        self.assertIn(
            tax_definition,
            self._map(tax_definition, fields.Datetime.add(self.today, days=6)),
        )


class TestICMSSingleCandidate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_fiscal_fixture_files(cls.env)
        cls.today = fields.Datetime.now()
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.product = cls.env.ref("product.product_product_1")
        ncm = cls.env["l10n_br_fiscal.ncm"]
        cls.ncm_a = ncm.create({"code": "9999.99.98", "name": "NCM A"})
        cls.ncm_b = ncm.create({"code": "9999.99.97", "name": "NCM B"})
        cls.regulation = cls.env["l10n_br_fiscal.icms.regulation"].create(
            {"name": "Single candidate"}
        )
        cls.generic = cls._create_icms_definition(
            "l10n_br_fiscal.tax_icms_12",
            date_end=fields.Datetime.subtract(cls.today, days=1),
        )
        cls._create_icms_definition(
            "l10n_br_fiscal.tax_icms_18",
            ncm_ids=[Command.set(cls.ncm_a.ids)],
        )

    @classmethod
    def _create_icms_definition(cls, tax_xmlid, **kwargs):
        vals = {
            "icms_regulation_id": cls.regulation.id,
            "tax_group_id": cls.env.ref("l10n_br_fiscal.tax_group_icms").id,
            "state_from_id": cls.company.state_id.id,
            "state_to_ids": [Command.set(cls.company.state_id.ids)],
            "tax_id": cls.env.ref(tax_xmlid).id,
            "state": "approved",
        }
        vals.update(kwargs)
        return cls.env["l10n_br_fiscal.tax.definition"].create(vals)

    def _map(self, reference_date):
        _taxes, tax_definitions = self.regulation._map_tax_def_icms(
            self.company,
            self.company.partner_id,
            self.product,
            ncm=self.ncm_b,
            nbm=self.env["l10n_br_fiscal.nbm"],
            cest=self.env["l10n_br_fiscal.cest"],
            operation_line=self.env.ref("l10n_br_fiscal.fo_venda_venda"),
            reference_date=reference_date,
        )
        return tax_definitions

    def test_single_candidate_restricted_to_another_ncm(self):
        """Once the generic rule expires, the rule of NCM A is the only
        candidate left and must not be applied to a product of NCM B."""
        backdated = fields.Datetime.subtract(self.today, days=2)
        self.assertEqual(self._map(backdated), self.generic)
        self.assertFalse(self._map(self.today))


@tagged("post_install", "-at_install")
class TestDocumentReferenceDate(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_fiscal_fixture_files(cls.env)
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.today = fields.Datetime.now()
        cls.tax_ipi_nt = cls.env.ref("l10n_br_fiscal.tax_ipi_nt")
        cls.env.ref("l10n_br_fiscal.fo_venda_revenda_ipi_nt").write(
            {
                "date_start": fields.Datetime.subtract(cls.today, days=90),
                "date_end": fields.Datetime.subtract(cls.today, days=30),
            }
        )

    def _new_line_taxes(self, document_date):
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.company
        doc_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        doc_form.document_date = document_date
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = self.env.ref("product.product_product_6")
            return line_form.fiscal_tax_ids

    def test_backdated_document_uses_rule_valid_on_its_date(self):
        backdated = fields.Datetime.subtract(self.today, days=60)
        self.assertIn(self.tax_ipi_nt, self._new_line_taxes(backdated))
        self.assertNotIn(self.tax_ipi_nt, self._new_line_taxes(self.today))

    def test_changing_the_document_date_maps_the_lines_again(self):
        """The line is mapped when it is added; the date typed afterwards has to
        map it again, otherwise the taxes stay on the date it had before."""
        backdated = fields.Datetime.subtract(self.today, days=60)
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.company
        doc_form.partner_id = self.env.ref("l10n_br_base.res_partner_cliente1_sp")
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        doc_form.document_date = self.today
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = self.env.ref("product.product_product_6")
            self.assertNotIn(self.tax_ipi_nt, line_form.fiscal_tax_ids)
        doc_form.document_date = backdated
        with doc_form.fiscal_line_ids.edit(0) as line_form:
            self.assertIn(self.tax_ipi_nt, line_form.fiscal_tax_ids)
        doc_form.document_date = self.today
        with doc_form.fiscal_line_ids.edit(0) as line_form:
            self.assertNotIn(self.tax_ipi_nt, line_form.fiscal_tax_ids)


@tagged("post_install", "-at_install")
class TestDifalDestinationRuleGap(TransactionCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        load_fiscal_fixture_files(cls.env)
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.company = cls.env.ref("l10n_br_base.empresa_lucro_presumido")
        cls.env.user.company_ids |= cls.company
        cls.env.user.company_id = cls.company
        cls.today = fields.Datetime.now()
        cls.partner = cls.env.ref("l10n_br_base.res_partner_cliente5_pe")
        cls.partner.ind_ie_dest = "9"
        pe_internal = cls.env.ref(
            "l10n_br_fiscal.tax_icms_regulation_pe_pe_20_50_default"
        )
        pe_internal.date_end = fields.Datetime.subtract(cls.today, days=30)
        pe_internal.copy(
            {
                "tax_id": cls.env.ref("l10n_br_fiscal.tax_icms_18").id,
                "date_start": fields.Datetime.add(cls.today, days=30),
                "date_end": False,
                "state": "approved",
            }
        )

    def _new_line(self, document_date):
        doc_form = Form(
            self.env["l10n_br_fiscal.document"].with_context(
                default_fiscal_operation_type="out",
            )
        )
        doc_form.company_id = self.company
        doc_form.partner_id = self.partner
        doc_form.fiscal_operation_id = self.env.ref("l10n_br_fiscal.fo_venda")
        doc_form.document_date = document_date
        with doc_form.fiscal_line_ids.new() as line_form:
            line_form.product_id = self.env.ref("product.product_product_6")
            line_form.price_unit = 100.0
            line_form.quantity = 1.0
        return doc_form.save().fiscal_line_ids

    def test_no_difal_without_destination_rule(self):
        """Between the end of the destination internal rule and the start of
        the next one there is no destination rate: the DIFAL is not computed."""
        line = self._new_line(fields.Datetime.subtract(self.today, days=60))
        self.assertEqual(line.icms_destination_value, 13.5)
        line = self._new_line(self.today)
        self.assertEqual(line.icms_destination_value, 0.0)
        self.assertEqual(line.icms_origin_value, 0.0)
        self.assertEqual(line.icms_destination_base, 0.0)
        self.assertEqual(line.icms_destination_percent, 0.0)
