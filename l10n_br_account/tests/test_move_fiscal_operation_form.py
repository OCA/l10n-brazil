# Copyright 2026 KMEE INFORMATICA LTDA - Luis Felipe Mileo <mileo@kmee.com.br>
# License AGPL-3.0 or later (http://www.gnu.org/licenses/agpl.html).

from odoo import fields
from odoo.tests import Form, tagged

from .common import AccountMoveBRCommon


@tagged("post_install", "-at_install")
class TestMoveFiscalOperationForm(AccountMoveBRCommon):
    """A draft invoice saved without fiscal document gets a document type and a
    fiscal operation later in the form view: once saved, it has its fiscal
    document and every product line its fiscal document line, with the taxes
    of the operation; discarding the form keeps the invoice as it was."""

    chart_template = "generic_coa"

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.env["account.chart.template"].load_fiscal_taxes(
            companies=[cls.company_data["company"]]
        )
        cls.configure_normal_company_taxes()
        cls.env = cls.env(context=dict(cls.env.context, tracking_disable=True))
        cls.fo_venda = cls.env.ref("l10n_br_fiscal.fo_venda")
        cls.document_type = cls.env.ref("l10n_br_fiscal.document_55")

    def _create_invoice(self, **kwargs):
        vals = {
            "move_type": "out_invoice",
            "invoice_date": fields.Date.from_string("2019-01-01"),
            "partner_id": self.partner_a.id,
            "invoice_line_ids": [
                (
                    0,
                    0,
                    {
                        "product_id": self.product_a.id,
                        "quantity": 2.0,
                        "price_unit": price_unit,
                    },
                )
                for price_unit in (100.0, 50.0)
            ],
        }
        vals.update(kwargs)
        return self.env["account.move"].create(vals)

    def _create_invoice_without_operation(self):
        invoice = self._create_invoice()
        self.assertFalse(invoice.fiscal_document_id)
        self.assertFalse(invoice.fiscal_operation_id)
        self.assertFalse(invoice.invoice_line_ids.fiscal_operation_id)
        self.assertFalse(invoice.invoice_line_ids.fiscal_document_line_id)
        return invoice

    def _reference_invoice(self):
        return self._create_invoice(
            document_type_id=self.document_type.id,
            document_serie_id=self.empresa_lc_document_55_serie_1.id,
            fiscal_operation_id=self.fo_venda.id,
        )

    def _set_operation(self, move_form):
        move_form.document_type_id = self.document_type
        move_form.document_serie_id = self.empresa_lc_document_55_serie_1
        move_form.fiscal_operation_id = self.fo_venda

    def test_operation_chosen_later_recomputes_the_invoice(self):
        invoice = self._create_invoice_without_operation()
        reference = self._reference_invoice()
        self.assertTrue(reference.invoice_line_ids[0].icms_value)

        move_form = Form(invoice)
        self._set_operation(move_form)
        self.assertAlmostEqual(move_form.amount_total, reference.amount_total, places=2)
        with move_form.invoice_line_ids.edit(0) as line_form:
            self.assertEqual(line_form.fiscal_operation_id, self.fo_venda)
            self.assertAlmostEqual(
                line_form.icms_value,
                reference.invoice_line_ids[0].icms_value,
                places=2,
            )
        move_form.save()
        self._assert_like_reference(invoice, reference)

    def test_operation_given_later_by_write(self):
        """The same without the form view (by code, by another module)."""
        invoice = self._create_invoice_without_operation()
        reference = self._reference_invoice()
        invoice.write(
            {
                "document_type_id": self.document_type.id,
                "document_serie_id": self.empresa_lc_document_55_serie_1.id,
                "fiscal_operation_id": self.fo_venda.id,
            }
        )
        self._assert_like_reference(invoice, reference)

    def test_discount_of_the_line_is_kept(self):
        invoice = self._create_invoice_without_operation()
        invoice.invoice_line_ids[0].discount = 10.0
        invoice.write(
            {
                "document_type_id": self.document_type.id,
                "document_serie_id": self.empresa_lc_document_55_serie_1.id,
                "fiscal_operation_id": self.fo_venda.id,
            }
        )
        line = invoice.invoice_line_ids[0]
        self.assertTrue(line.fiscal_document_line_id)
        self.assertAlmostEqual(line.discount, 10.0, places=2)
        self.assertAlmostEqual(line.discount_value, 20.0, places=2)
        self.assertAlmostEqual(line.price_total, 180.0, places=2)

    def _assert_like_reference(self, invoice, reference):
        self.assertTrue(invoice.fiscal_document_id)
        self.assertEqual(invoice.fiscal_operation_id, self.fo_venda)
        self.assertEqual(invoice.document_type_id, self.document_type)
        lines = invoice.invoice_line_ids
        for line, ref_line in zip(lines, reference.invoice_line_ids, strict=True):
            self.assertEqual(line.fiscal_operation_id, self.fo_venda)
            self.assertTrue(line.fiscal_document_line_id)
            self.assertEqual(
                line.fiscal_document_line_id.document_id, invoice.fiscal_document_id
            )
            self.assertEqual(
                line.fiscal_operation_line_id, ref_line.fiscal_operation_line_id
            )
            self.assertEqual(line.fiscal_tax_ids, ref_line.fiscal_tax_ids)
            self.assertEqual(line.tax_ids, ref_line.tax_ids)
            self.assertAlmostEqual(line.price_total, ref_line.price_total, places=2)
            self.assertAlmostEqual(line.icms_value, ref_line.icms_value, places=2)
            self.assertAlmostEqual(line.pis_value, ref_line.pis_value, places=2)
            self.assertAlmostEqual(
                line.amount_tax_included, ref_line.amount_tax_included, places=2
            )
        self.assertEqual(
            invoice.fiscal_document_id.fiscal_line_ids, lines.fiscal_document_line_id
        )
        self.assertAlmostEqual(invoice.amount_total, reference.amount_total, places=2)
        invoice.action_post()
        self.assertEqual(invoice.state, "posted")

    def test_operation_chosen_and_discarded(self):
        invoice = self._create_invoice_without_operation()
        amount_total = invoice.amount_total
        move_form = Form(invoice)
        self._set_operation(move_form)
        del move_form
        invoice.invalidate_recordset()
        invoice.invoice_line_ids.invalidate_recordset()
        self.assertFalse(invoice.fiscal_document_id)
        self.assertFalse(invoice.fiscal_operation_id)
        self.assertFalse(invoice.invoice_line_ids.fiscal_document_line_id)
        self.assertAlmostEqual(invoice.amount_total, amount_total, places=2)
